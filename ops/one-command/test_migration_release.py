"""Synthetic tests for the recovered migration and rollback sequencing."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from migration_operator import (
    Application,
    create_private_migrator_log,
    retained_migrators_quiescent,
    run_migration_phase,
)
from migration_release import (
    ApplicationRecovered,
    MigrationOperations,
    MigrationRelease,
    RecoveryRequired,
    execute_migration,
)

SERVICES = ("backend", "worker", "frontend")
IMAGE_ID = "sha256:" + "a" * 64


class MigrationReleaseTests(unittest.TestCase):
    def setUp(self):
        self.release = MigrationRelease(
            "old-head", "new-head", "old-app", "new-app", "compat"
        )
        self.calls = Mock()
        self.calls.read_schema.return_value = ("old-head",)
        self.calls.migrator_quiescent.return_value = True
        self.operations = MigrationOperations(
            **{
                name: getattr(self.calls, name)
                for name in MigrationOperations.__dataclass_fields__
            }
        )

    def test_success_activates_compatible_restore_runtime_before_switch(self):
        self.calls.read_schema.side_effect = [
            ("old-head",),
            ("new-head",),
            ("new-head",),
        ]
        execute_migration(self.release, self.operations)
        self.assertEqual(
            self.calls.mock_calls,
            [
                call.migrator_quiescent(),
                call.read_schema(),
                call.inhibit_restore(),
                call.migrate("new-head"),
                call.migrator_quiescent(),
                call.read_schema(),
                call.prepare_restore_runtime("new-head"),
                call.start_and_verify("new-app", "new-head"),
                call.read_schema(),
            ],
        )

    def test_interrupt_while_migrator_can_still_run_keeps_services_fenced(self):
        self.calls.migrate.side_effect = InterruptedError
        self.calls.migrator_quiescent.side_effect = [True, False]
        with self.assertRaisesRegex(RecoveryRequired, "still running"):
            execute_migration(self.release, self.operations)
        self.calls.inhibit_restore.assert_called_once()
        self.calls.prepare_restore_runtime.assert_not_called()
        self.calls.start_and_verify.assert_not_called()
        self.calls.fence_application.assert_not_called()

    def test_failed_migration_uses_previous_app_only_if_schema_is_still_old(self):
        self.calls.migrate.side_effect = RuntimeError("migration failed")
        with self.assertRaises(ApplicationRecovered) as result:
            execute_migration(self.release, self.operations)
        self.assertEqual(result.exception.revision, "old-app")
        self.calls.start_and_verify.assert_called_once_with("old-app", "old-head")
        self.calls.migrate.assert_called_once()

    def test_failed_rollout_uses_compatibility_app_without_repeating_migration(self):
        self.calls.read_schema.side_effect = [("old-head",)] + [("new-head",)] * 4
        self.calls.start_and_verify.side_effect = [RuntimeError("health failed"), None]
        with self.assertRaises(ApplicationRecovered) as result:
            execute_migration(self.release, self.operations)
        self.assertEqual(result.exception.schema, "new-head")
        self.assertEqual(
            self.calls.start_and_verify.call_args_list,
            [
                call("new-app", "new-head"),
                call("compat", "new-head"),
            ],
        )
        self.calls.migrate.assert_called_once()
        self.assertEqual(self.calls.inhibit_restore.call_count, 2)

    def test_uncertain_migrator_after_candidate_start_reestablishes_fences(self):
        self.calls.read_schema.side_effect = [("old-head",), ("new-head",)]
        self.calls.migrator_quiescent.side_effect = [True, True, False]
        self.calls.start_and_verify.side_effect = RuntimeError("candidate health failed")
        with self.assertRaisesRegex(RecoveryRequired, "uncertain"):
            execute_migration(self.release, self.operations)
        self.assertEqual(self.calls.inhibit_restore.call_count, 2)
        self.calls.fence_application.assert_called_once()
        self.calls.prepare_restore_runtime.assert_called_once_with("new-head")
        self.calls.start_and_verify.assert_called_once_with("new-app", "new-head")
        calls = self.calls.mock_calls
        last_quiescent = max(i for i, item in enumerate(calls) if item == call.migrator_quiescent())
        last_inhibit = max(i for i, item in enumerate(calls) if item == call.inhibit_restore())
        self.assertLess(last_inhibit, last_quiescent)
        self.assertLess(calls.index(call.fence_application()), last_quiescent)

    def test_partial_candidate_start_leaves_no_writers_and_restore_inhibited(self):
        state = {"restore_inhibited": False, "writers_running": False}

        def inhibit():
            state["restore_inhibited"] = True

        def activate_runtime(_schema):
            state["restore_inhibited"] = False

        def start_candidate(_revision, _schema):
            state["writers_running"] = True
            raise RuntimeError("partial application start")

        def fence():
            state["writers_running"] = False

        self.calls.inhibit_restore.side_effect = inhibit
        self.calls.prepare_restore_runtime.side_effect = activate_runtime
        self.calls.start_and_verify.side_effect = start_candidate
        self.calls.fence_application.side_effect = fence
        self.calls.read_schema.side_effect = [("old-head",), ("new-head",)]
        self.calls.migrator_quiescent.side_effect = [True, True, False]
        with self.assertRaises(RecoveryRequired):
            execute_migration(self.release, self.operations)
        self.assertEqual(state, {"restore_inhibited": True, "writers_running": False})

    def test_failed_reinhibition_still_fences_a_started_candidate(self):
        self.calls.read_schema.side_effect = [("old-head",), ("new-head",)]
        self.calls.start_and_verify.side_effect = RuntimeError("candidate health failed")
        self.calls.inhibit_restore.side_effect = [None, RuntimeError("inhibition failed")]
        with self.assertRaises(RecoveryRequired):
            execute_migration(self.release, self.operations)
        self.calls.fence_application.assert_called_once()
        self.calls.start_and_verify.assert_called_once()

    def test_partial_runtime_activation_reinhibits_before_uncertain_migrator_check(self):
        self.calls.read_schema.side_effect = [("old-head",), ("new-head",)]
        self.calls.migrator_quiescent.side_effect = [True, True, False]
        self.calls.prepare_restore_runtime.side_effect = RuntimeError("runtime activation interrupted")
        with self.assertRaisesRegex(RecoveryRequired, "uncertain"):
            execute_migration(self.release, self.operations)
        self.assertEqual(self.calls.inhibit_restore.call_count, 2)
        self.calls.start_and_verify.assert_not_called()

    def test_partial_recovery_runtime_activation_reinhibits_again(self):
        self.calls.migrate.side_effect = RuntimeError("migration failed")
        self.calls.prepare_restore_runtime.side_effect = RuntimeError("partial runtime activation")
        with self.assertRaises(RecoveryRequired):
            execute_migration(self.release, self.operations)
        self.assertEqual(self.calls.inhibit_restore.call_count, 3)
        self.calls.start_and_verify.assert_not_called()

    def test_failed_recovery_start_reinhibits_and_refences_writers(self):
        self.calls.migrate.side_effect = RuntimeError("migration failed")
        self.calls.start_and_verify.side_effect = RuntimeError("partial recovery start")
        with self.assertRaises(RecoveryRequired):
            execute_migration(self.release, self.operations)
        self.assertEqual(self.calls.inhibit_restore.call_count, 3)
        self.assertEqual(self.calls.fence_application.call_count, 2)

    def test_empty_multiple_or_unknown_schema_blocks_recovery(self):
        self.calls.migrate.side_effect = RuntimeError("migration failed")
        for observed in ((), ("old-head", "new-head"), ("unknown",)):
            with self.subTest(observed=observed):
                self.calls.read_schema.side_effect = [("old-head",), observed]
                with self.assertRaisesRegex(RecoveryRequired, "No approved app"):
                    execute_migration(self.release, self.operations)
        self.calls.start_and_verify.assert_not_called()
        self.calls.prepare_restore_runtime.assert_not_called()

    def test_failed_recovery_runtime_check_prevents_starting_compatibility_app(self):
        self.calls.read_schema.side_effect = [("old-head",), ("new-head",)]
        self.calls.migrate.side_effect = RuntimeError(
            "migration process failed after commit"
        )
        self.calls.prepare_restore_runtime.side_effect = RuntimeError(
            "restore pin drift"
        )
        with self.assertRaisesRegex(RecoveryRequired, "Could not verify"):
            execute_migration(self.release, self.operations)
        self.calls.start_and_verify.assert_not_called()

    def test_failure_to_fence_candidate_prevents_compatibility_switch(self):
        self.calls.read_schema.side_effect = [("old-head",), ("new-head",)]
        self.calls.start_and_verify.side_effect = RuntimeError("health failed")
        self.calls.fence_application.side_effect = RuntimeError("backend still writing")
        with self.assertRaisesRegex(RecoveryRequired, "Could not verify"):
            execute_migration(self.release, self.operations)
        self.calls.start_and_verify.assert_called_once_with("new-app", "new-head")
        self.assertEqual(self.calls.inhibit_restore.call_count, 2)


class MigrationOperatorTests(unittest.TestCase):
    def setUp(self):
        self.release = MigrationRelease("old-head", "new-head", "old", "new", "compat")
        self.controller = Mock()
        self.controller.compose.return_value = b"c" * 64 + b"\n"
        self.apps = {
            rev: Application(
                Path(f"/approved/{rev}.yaml"),
                {service: {"id": IMAGE_ID} for service in SERVICES},
            )
            for rev in ("old", "new", "compat")
        }
        self.callbacks = Mock()

    def phase(self, *, no_prior=True):
        with (
            TemporaryDirectory() as directory,
            patch(
                "migration_operator.retained_migrators_quiescent", return_value=no_prior
            ),
        ):
            run_migration_phase(
                self.release,
                self.controller,
                {},
                self.apps,
                {},
                migrator_log=Path(directory) / "migration.log",
                retained_migrators={},
                inhibit_restore=self.callbacks.inhibit,
                prepare_restore_runtime=self.callbacks.prepare_runtime,
                fence_application=self.callbacks.fence,
            )

    def test_existing_migrator_blocks_before_submission(self):
        with self.assertRaisesRegex(RecoveryRequired, "previous migrator"):
            self.phase(no_prior=False)
        self.controller.compose.assert_not_called()
        self.callbacks.prepare_runtime.assert_not_called()

    def test_interrupted_wait_keeps_writers_fenced_while_same_container_runs(self):
        self.controller.schema.return_value = "old-head"

        def verify_pin(_config, overrides, *args, **kwargs):
            self.assertEqual(overrides[0], self.apps["new"].override)
            self.assertEqual(
                json.loads(overrides[1].read_text())["services"]["backend"]["image"],
                IMAGE_ID,
            )
            return b"c" * 64 + b"\n"

        self.controller.compose.side_effect = verify_pin
        self.controller.docker.side_effect = [
            (IMAGE_ID + "\n").encode(),
            InterruptedError,
            b"running no\n",
        ]
        with self.assertRaisesRegex(RecoveryRequired, "outcome is uncertain"):
            self.phase()
        self.controller.compose.assert_called_once()
        self.controller.switch.assert_not_called()
        self.callbacks.inhibit.assert_called_once()
        self.callbacks.prepare_runtime.assert_not_called()
        self.controller.docker.assert_called_with(
            "inspect",
            "--format",
            "{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}",
            "c" * 64,
        )

    def test_invalid_migrator_image_id_is_rejected_before_submission(self):
        self.apps["new"].images["backend"]["id"] = "mutable:tag"
        with self.assertRaisesRegex(ValueError, "immutable backend image ID"):
            self.phase()
        self.controller.compose.assert_not_called()

    def test_application_failure_switches_pinned_compatibility_override(self):
        self.controller.schema.side_effect = ["old-head"] + ["new-head"] * 4
        self.controller.docker.side_effect = [
            (IMAGE_ID + "\n").encode(),
            b"0\n",
            b"Alembic log",
            b"exited no\n",
            b"exited no\n",
        ]
        self.controller.wait_smoke.side_effect = [RuntimeError("health"), None]
        with self.assertRaises(ApplicationRecovered) as outcome:
            self.phase()
        self.assertEqual(outcome.exception.revision, "compat")
        self.assertEqual(
            self.controller.switch.call_args_list,
            [
                call({}, self.apps["new"].override, self.apps["new"].images),
                call({}, self.apps["compat"].override, self.apps["compat"].images),
            ],
        )
        self.controller.compose.assert_called_once()
        self.callbacks.fence.assert_called_once()

    def test_migrator_with_restart_policy_is_not_quiescent(self):
        self.controller.schema.return_value = "old-head"
        self.controller.docker.side_effect = [
            (IMAGE_ID + "\n").encode(),
            b"0\n",
            b"Alembic log",
            b"exited always\n",
            b"exited always\n",
        ]
        with self.assertRaisesRegex(
            RecoveryRequired, "still running or its outcome is uncertain"
        ):
            self.phase()
        self.controller.switch.assert_not_called()
        self.callbacks.prepare_runtime.assert_not_called()

    def test_failed_submission_without_container_id_never_restarts_app(self):
        self.controller.schema.return_value = "old-head"
        self.controller.compose.side_effect = InterruptedError
        with self.assertRaisesRegex(RecoveryRequired, "outcome is uncertain"):
            self.phase()
        self.controller.docker.assert_not_called()
        self.controller.switch.assert_not_called()

    def test_migrator_with_unexpected_image_requires_operator_inspection(self):
        self.controller.schema.return_value = "old-head"
        self.controller.docker.return_value = b"different-image\n"
        with self.assertRaisesRegex(RecoveryRequired, "outcome is uncertain"):
            self.phase()
        self.controller.docker.assert_called_once_with(
            "inspect", "--format", "{{.Image}}", "c" * 64
        )
        self.controller.switch.assert_not_called()


class RetainedMigratorWitnessTests(unittest.TestCase):
    def test_inventory_and_container_identity_are_bound(self):
        identifier, image, finished = (
            "a" * 64,
            "sha256:" + "b" * 64,
            "2026-12-03T20:00:00Z",
        )
        approved = {identifier: (image, finished)}
        row = [
            identifier,
            image,
            "exited",
            False,
            False,
            0,
            finished,
            "no",
            "synthetic",
            "backend",
            "True",
        ]
        controller = Mock()
        controller.docker.side_effect = [
            (identifier + "\n").encode(),
            json.dumps(row).encode(),
        ]
        self.assertTrue(retained_migrators_quiescent(controller, "synthetic", approved))
        inspect_args = controller.docker.call_args.args
        self.assertEqual(inspect_args[0:2], ("inspect", "--format"))
        self.assertNotIn(".Config.Env", inspect_args[2])
        for index, value in (
            (0, "d" * 64),
            (1, "sha256:" + "c" * 64),
            (2, "created"),
            (3, True),
            (4, True),
            (5, 1),
            (6, "different"),
            (7, "always"),
            (8, "other-project"),
            (9, "worker"),
            (10, "False"),
        ):
            changed = list(row)
            changed[index] = value
            controller.docker.side_effect = [
                (identifier + "\n").encode(),
                json.dumps(changed).encode(),
            ]
            self.assertFalse(
                retained_migrators_quiescent(controller, "synthetic", approved)
            )
        controller.docker.side_effect = [(identifier + "\n" + "d" * 64 + "\n").encode()]
        self.assertFalse(
            retained_migrators_quiescent(controller, "synthetic", approved)
        )

    def test_current_migrator_is_excluded_but_unknown_oneoffs_block(self):
        current = "d" * 64
        controller = Mock()
        controller.docker.return_value = (current + "\n").encode()
        self.assertTrue(
            retained_migrators_quiescent(controller, "synthetic", {}, current=current)
        )
        controller.docker.return_value = (current + "\n" + "e" * 64 + "\n").encode()
        self.assertFalse(
            retained_migrators_quiescent(controller, "synthetic", {}, current=current)
        )

    def test_empty_and_malformed_inventory_fail_closed(self):
        controller = Mock()
        controller.docker.return_value = b""
        self.assertTrue(retained_migrators_quiescent(controller, "synthetic", {}))
        self.assertFalse(
            retained_migrators_quiescent(controller, "synthetic", {"bad": ("bad", "")})
        )
        controller.docker.side_effect = RuntimeError("daemon unavailable")
        self.assertFalse(retained_migrators_quiescent(controller, "synthetic", {}))


class EvidenceFileTests(unittest.TestCase):
    def test_requires_owned_private_directory_and_never_overwrites(self):
        import os

        with TemporaryDirectory() as directory:
            path = Path(directory) / "migration.log"
            fd = create_private_migrator_log(path)
            os.close(fd)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                create_private_migrator_log(path)
            path.unlink()
            path.symlink_to(Path(directory) / "outside")
            with self.assertRaises(FileExistsError):
                create_private_migrator_log(path)
            os.chmod(directory, 0o755)
            with self.assertRaisesRegex(ValueError, "private"):
                create_private_migrator_log(Path(directory) / "other.log")
