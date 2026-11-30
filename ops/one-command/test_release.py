"""Test the fail-closed decisions without a production daemon."""
import importlib.machinery
import importlib.util
import io
import json
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from migration_operator import Application, run_migration_phase
from migration_release import (
    ApplicationRecovered,
    MigrationOperations,
    MigrationRelease,
    RecoveryRequired,
    execute_migration,
)

loader = importlib.machinery.SourceFileLoader("finanse_release", str(Path(__file__).with_name("finanse-release")))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
release = importlib.util.module_from_spec(spec)
loader.exec_module(release)


class ReleaseTests(unittest.TestCase):
    def test_docs_and_tests_do_not_roll_out(self):
        self.assertFalse(release.application_scope(["docs/PLAN.md", "frontend/src/Foo.test.tsx"]))
        self.assertTrue(release.application_scope(["frontend/src/Foo.tsx"]))

    def test_sensitive_changes_require_the_manual_path(self):
        for path in ("backend/migrations/versions/a.py", "backend/app/config.py",
                     "backend/requirements.txt", "frontend/nginx.conf", ".github/workflows/ci.yml"):
            with self.subTest(path=path), self.assertRaisesRegex(RuntimeError, "Manual release required"):
                release.application_scope(["frontend/src/Foo.tsx", path])

    def test_preserves_hardening_and_refuses_ambiguous_override(self):
        previous = "a" * 40
        candidate = {"images": {s: {"tag": f"local/finanse-{s}:" + "b" * 40} for s in release.SERVICES}}
        old = "services:\n" + "".join(f"  {s}:\n    image: local/finanse-{s}:{previous}\n"
                                     for s in release.SERVICES) + "    read_only: true\n"
        updated = release.app_override(old, previous, candidate)
        self.assertEqual(updated, old.replace(previous, "b" * 40))
        with self.assertRaisesRegex(RuntimeError, "Cannot preserve"):
            release.app_override(old + old, previous, candidate)

    def test_archive_refuses_unapproved_tag(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "images.tar.gz"
            data = json.dumps([{"RepoTags": ["unexpected:production"]}]).encode()
            with tarfile.open(path, "w:gz") as stream:
                member = tarfile.TarInfo("manifest.json")
                member.size = len(data)
                stream.addfile(member, io.BytesIO(data))
            with self.assertRaisesRegex(RuntimeError, "unapproved tags"):
                release.verify_archive(path, {"backend": {"tag": "expected:release"}})

    def test_render_rejects_removed_hardening_even_if_images_are_correct(self):
        images = {s: {"tag": f"{s}:new"} for s in release.SERVICES}
        before = {"services": {s: {"image": f"{s}:old", "user": "10001:10001",
                                   "read_only": True, "volumes": []}
                               for s in release.SERVICES}}
        after = {"services": {s: {**before["services"][s], "image": images[s]["tag"]}
                              for s in release.SERVICES}}
        release.compare_compose(before, after, {"images": images})
        del after["services"]["worker"]["read_only"]
        with self.assertRaisesRegex(RuntimeError, "rendered Compose configuration change"):
            release.compare_compose(before, after, {"images": images})

    def test_rollback_uses_only_approved_images_and_checks_runtime(self):
        old = {name: {"tag": name + ":old", "id": "expected"} for name in release.SERVICES}
        stable = {"postgres": ["container", "image", "time"]}
        with (patch.object(release, "images") as pins,
              patch.object(release, "compose") as compose,
              patch.object(release, "wait_smoke") as smoke):
            release.restore_application({}, "/exact/old.yaml", old, stable)
            pins.assert_called_once_with(old)
            compose.assert_called_once_with({}, "/exact/old.yaml", "up", "-d", "--no-deps", "--no-build",
                                            "backend", "worker", "frontend", timeout=150)
            smoke.assert_called_once_with({}, old, stable)
            compose.reset_mock()
            pins.side_effect = RuntimeError("rollback image changed")
            with self.assertRaisesRegex(RuntimeError, "rollback image changed"):
                release.restore_application({}, "/exact/old.yaml", old, stable)
            compose.assert_not_called()



class MigrationReleaseTests(unittest.TestCase):
    def setUp(self):
        self.release = MigrationRelease("old-head", "new-head", "old-app", "new-app", "compat")
        self.calls = Mock()
        self.calls.read_schema.return_value = ("old-head",)
        self.calls.migrator_quiescent.return_value = True
        self.operations = MigrationOperations(
            **{name: getattr(self.calls, name) for name in MigrationOperations.__dataclass_fields__}
        )

    def test_success_activates_compatible_restore_runtime_before_switch(self):
        self.calls.read_schema.side_effect = [("old-head",), ("new-head",), ("new-head",)]
        execute_migration(self.release, self.operations)
        self.assertEqual(self.calls.mock_calls, [
            call.migrator_quiescent(), call.read_schema(), call.inhibit_restore(),
            call.migrate("new-head"), call.migrator_quiescent(), call.read_schema(),
            call.prepare_restore_runtime("new-head"), call.start_and_verify("new-app", "new-head"),
            call.read_schema(),
        ])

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
        self.assertEqual(self.calls.start_and_verify.call_args_list, [
            call("new-app", "new-head"), call("compat", "new-head"),
        ])
        self.calls.migrate.assert_called_once()
        self.assertEqual(self.calls.inhibit_restore.call_count, 2)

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
        self.calls.migrate.side_effect = RuntimeError("migration process failed after commit")
        self.calls.prepare_restore_runtime.side_effect = RuntimeError("restore pin drift")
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

class MigrationOperatorTests(unittest.TestCase):
    def setUp(self):
        self.release = MigrationRelease("old-head", "new-head", "old", "new", "compat")
        self.controller = Mock()
        self.controller.compose.return_value = b"c" * 64 + b"\n"
        self.apps = {
            rev: Application(Path(f"/approved/{rev}.yaml"), {service: {"id": rev} for service in release.SERVICES})
            for rev in ("old", "new", "compat")
        }
        self.callbacks = Mock()

    def phase(self):
        with TemporaryDirectory() as directory:
            run_migration_phase(
                self.release, self.controller, {}, self.apps, {},
                migrator_log=Path(directory) / "migration.log",
                inhibit_restore=self.callbacks.inhibit,
                prepare_restore_runtime=self.callbacks.prepare_runtime,
                fence_application=self.callbacks.fence,
            )

    def test_interrupted_wait_keeps_writers_fenced_while_same_container_runs(self):
        self.controller.schema.return_value = "old-head"
        self.controller.docker.side_effect = [b"new\n", InterruptedError, b"running\n"]
        with self.assertRaisesRegex(RecoveryRequired, "outcome is uncertain"):
            self.phase()
        self.controller.compose.assert_called_once()
        self.controller.switch.assert_not_called()
        self.callbacks.inhibit.assert_called_once()
        self.callbacks.prepare_runtime.assert_not_called()
        self.controller.docker.assert_called_with("inspect", "--format", "{{.State.Status}}", "c" * 64)

    def test_application_failure_switches_pinned_compatibility_override(self):
        self.controller.schema.side_effect = ["old-head"] + ["new-head"] * 4
        self.controller.docker.side_effect = [b"new\n", b"0\n", b"Alembic log", b"exited\n", b"exited\n"]
        self.controller.wait_smoke.side_effect = [RuntimeError("health"), None]
        with self.assertRaises(ApplicationRecovered) as outcome:
            self.phase()
        self.assertEqual(outcome.exception.revision, "compat")
        self.assertEqual(self.controller.switch.call_args_list, [
            call({}, self.apps["new"].override), call({}, self.apps["compat"].override),
        ])
        self.controller.compose.assert_called_once()
        self.callbacks.fence.assert_called_once()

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
        self.controller.docker.assert_called_once_with("inspect", "--format", "{{.Image}}", "c" * 64)
        self.controller.switch.assert_not_called()
