"""Exercise the backup lock preamble in separate processes, without backup access."""

import fcntl
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from migration_operator import (
    BackupOutcomeUnknown,
    run_prepared_migration,
    run_verified_backup,
)
from migration_release import MigrationRelease


class BackupLockHandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="finanse-lock-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lock = self.root / "operation.lock"
        self.lock.touch(mode=0o600)
        original = (Path(__file__).parent / "backup-restore").read_text()
        marker = "# END OPERATION LOCK ACQUISITION\n"
        self.assertEqual(original.count(marker), 1)
        preamble = original.split(marker, 1)[0] + marker
        self.assertNotIn("make -C /docker/finanse", preamble)
        preamble = preamble.replace(
            "/run/lock/finanse-backup-restore.lock", str(self.lock)
        ).replace("flock -x -w 20 9", "flock -x -w 1 9")
        self.script = self.root / "lock-only.sh"
        self.script.write_text(preamble)
        self.args = ["bash", str(self.script), "a" * 40, "schema", str(self.root)]

    def run_script(self, *args, pass_fds=()):
        return subprocess.run(
            [*self.args, *args],
            pass_fds=pass_fds,
            cwd=self.root,
            capture_output=True,
            timeout=5,
            check=False,
        ).returncode

    def lock_is_available_to_another_process(self):
        return (
            subprocess.run(
                ["flock", "-n", str(self.lock), "true"],
                cwd=self.root,
                capture_output=True,
                timeout=5,
                check=False,
            ).returncode
            == 0
        )

    def test_existing_three_argument_mode_takes_the_lock(self):
        self.assertEqual(self.run_script(), 0)
        fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertNotEqual(self.run_script(), 0)

    def test_inherited_descriptor_retains_the_parents_lock(self):
        fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.run_script(str(fd), pass_fds=(fd,)), 0)
        self.assertFalse(self.lock_is_available_to_another_process())

    def test_child_can_lock_inherited_descriptor_for_parent(self):
        fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, fd)
        self.assertEqual(self.run_script(str(fd), pass_fds=(fd,)), 0)
        self.assertFalse(self.lock_is_available_to_another_process())

    def test_wrong_closed_or_invalid_descriptors_fail(self):
        other = self.root / "other.lock"
        other.touch()
        fd = os.open(other, os.O_RDWR)
        self.addCleanup(os.close, fd)
        self.assertNotEqual(self.run_script(str(fd), pass_fds=(fd,)), 0)
        self.assertNotEqual(self.run_script("999"), 0)
        self.assertNotEqual(self.run_script("2"), 0)
        self.assertNotEqual(self.run_script("3", "extra"), 0)

    def test_unlocked_independent_descriptor_cannot_bypass_existing_lock(self):
        owner = os.open(self.lock, os.O_RDWR)
        contender = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, owner)
        self.addCleanup(os.close, contender)
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertNotEqual(self.run_script(str(contender), pass_fds=(contender,)), 0)
        self.assertFalse(self.lock_is_available_to_another_process())

    def test_operator_passes_lock_and_validates_restored_snapshot(self):
        fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        response = {
            "snapshot": "a" * 64,
            "restored_snapshot": "a" * 64,
            "schema": "schema",
            "ledger_ok": True,
            "retention_ok": True,
        }
        helper = self.root / "fake-backup"
        helper.write_text(
            "#!/usr/bin/python3\nimport fcntl,sys\n"
            "fcntl.flock(int(sys.argv[4]), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            f"print({json.dumps(json.dumps(response))})\n"
        )
        helper.chmod(0o700)
        result = run_verified_backup(
            helper, "a" * 40, "schema", self.root, lock_fd=fd, lock_path=self.lock
        )
        self.assertEqual(result, response)
        self.assertFalse(self.lock_is_available_to_another_process())

        response["restored_snapshot"] = "b" * 64
        helper.write_text(
            f"#!/usr/bin/python3\nprint({json.dumps(json.dumps(response))})\n"
        )
        with self.assertRaisesRegex(BackupOutcomeUnknown, "evidence is invalid"):
            run_verified_backup(
                helper, "a" * 40, "schema", self.root, lock_fd=fd, lock_path=self.lock
            )
        self.assertFalse(self.lock_is_available_to_another_process())

    def test_operator_rejects_descriptor_for_different_file(self):
        other = self.root / "other.lock"
        other.touch()
        fd = os.open(other, os.O_RDWR)
        self.addCleanup(os.close, fd)
        with self.assertRaisesRegex(ValueError, "does not match"):
            run_verified_backup(
                self.root / "must-not-run",
                "a" * 40,
                "schema",
                self.root,
                lock_fd=fd,
                lock_path=self.lock,
            )

    def test_successful_parent_with_live_child_is_uncertain(self):
        fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, fd)
        child_pid = self.root / "child.pid"
        response = {
            "snapshot": "a" * 64,
            "restored_snapshot": "a" * 64,
            "schema": "schema",
            "ledger_ok": True,
            "retention_ok": True,
        }
        helper = self.root / "backup-with-child"
        helper.write_text(
            "#!/usr/bin/python3\nimport subprocess\nfrom pathlib import Path\n"
            "child = subprocess.Popen(['/usr/bin/python3', '-c', 'import time; time.sleep(60)'])\n"
            f"Path({str(child_pid)!r}).write_text(str(child.pid))\n"
            f"print({json.dumps(json.dumps(response))})\n"
        )
        helper.chmod(0o700)
        try:
            with self.assertRaisesRegex(BackupOutcomeUnknown, "group is still alive"):
                run_verified_backup(
                    helper,
                    "a" * 40,
                    "schema",
                    self.root,
                    lock_fd=fd,
                    lock_path=self.lock,
                )
            self.assertFalse(self.lock_is_available_to_another_process())
        finally:
            if child_pid.exists():
                try:
                    os.kill(int(child_pid.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_timeout_reports_uncertainty_and_parent_retains_lock(self):
        fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        helper = self.root / "slow-backup"
        helper.write_text("#!/usr/bin/python3\nimport time\ntime.sleep(10)\n")
        helper.chmod(0o700)
        with self.assertRaises(BackupOutcomeUnknown):
            run_verified_backup(
                helper,
                "a" * 40,
                "schema",
                self.root,
                lock_fd=fd,
                lock_path=self.lock,
                timeout=1,
            )
        self.assertFalse(self.lock_is_available_to_another_process())

    def test_timeout_does_not_wait_for_descendant_holding_output(self):
        fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        helper = self.root / "backup-with-descendant"
        pid_file = self.root / "child.pid"
        helper.write_text(
            "#!/usr/bin/python3\nimport pathlib,subprocess,time\n"
            "child = subprocess.Popen(['/usr/bin/python3', '-c', 'import time; time.sleep(20)'], "
            "start_new_session=True)\n"
            f"pathlib.Path({str(pid_file)!r}).write_text(str(child.pid))\n"
            "time.sleep(20)\n"
        )
        helper.chmod(0o700)
        started = time.monotonic()
        try:
            with self.assertRaises(BackupOutcomeUnknown):
                run_verified_backup(
                    helper,
                    "a" * 40,
                    "schema",
                    self.root,
                    lock_fd=fd,
                    lock_path=self.lock,
                    timeout=1,
                )
            self.assertLess(time.monotonic() - started, 6)
            self.assertTrue(pid_file.exists())
            self.assertFalse(self.lock_is_available_to_another_process())
        finally:
            if pid_file.exists():
                try:
                    os.kill(int(pid_file.read_text()), signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def test_prepared_migration_stops_if_post_backup_gate_fails(self):
        backup_fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, backup_fd)
        deploy = self.root / "deploy.lock"
        deploy.touch(mode=0o600)
        deploy_fd = os.open(deploy, os.O_RDWR)
        self.addCleanup(os.close, deploy_fd)
        approval, fence, preflight = (
            Mock(),
            Mock(),
            Mock(side_effect=RuntimeError("drift")),
        )
        result = {"snapshot": "a" * 64}
        release = MigrationRelease("old", "new", "1" * 40, "2" * 40, "3" * 40)
        with (
            patch(
                "migration_operator.run_verified_backup", return_value=result
            ) as backup,
            patch("migration_operator.run_migration_phase") as migrate,
        ):
            with self.assertRaisesRegex(RuntimeError, "drift"):
                run_prepared_migration(
                    release,
                    Mock(),
                    {},
                    {},
                    {},
                    deploy_lock_fd=deploy_fd,
                    deploy_lock_path=deploy,
                    backup_lock_fd=backup_fd,
                    backup_lock_path=self.lock,
                    backup_executable=self.root / "backup",
                    evidence_directory=self.root,
                    retained_migrators={},
                    verify_approval=approval,
                    verify_initial_preflight=Mock(),
                    verify_locked_preflight=Mock(),
                    fence_and_drain=fence,
                    verify_backup_quiescent=Mock(return_value=True),
                    verify_fence_and_backup_binding=preflight,
                    inhibit_restore=Mock(),
                    prepare_restore_runtime=Mock(),
                    fence_application=Mock(),
                )
            approval.assert_called_once()
            fence.assert_called_once()
            backup.assert_called_once()
            preflight.assert_called_once_with(result)
            migrate.assert_not_called()
        self.assertFalse(self.lock_is_available_to_another_process())

    def test_prepared_migration_rejects_missing_approval_before_fencing(self):
        backup_fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, backup_fd)
        deploy = self.root / "deploy.lock"
        deploy.touch(mode=0o600)
        deploy_fd = os.open(deploy, os.O_RDWR)
        self.addCleanup(os.close, deploy_fd)
        release = MigrationRelease("old", "new", "1" * 40, "2" * 40, "3" * 40)
        fence = Mock()
        with patch("migration_operator.run_verified_backup") as backup:
            with self.assertRaisesRegex(RuntimeError, "approval"):
                run_prepared_migration(
                    release,
                    Mock(),
                    {},
                    {},
                    {},
                    deploy_lock_fd=deploy_fd,
                    deploy_lock_path=deploy,
                    backup_lock_fd=backup_fd,
                    backup_lock_path=self.lock,
                    backup_executable=self.root / "backup",
                    evidence_directory=self.root,
                    retained_migrators={},
                    verify_approval=Mock(side_effect=RuntimeError("approval")),
                    verify_initial_preflight=Mock(),
                    verify_locked_preflight=Mock(),
                    fence_and_drain=fence,
                    verify_backup_quiescent=Mock(return_value=True),
                    verify_fence_and_backup_binding=Mock(),
                    inhibit_restore=Mock(),
                    prepare_restore_runtime=Mock(),
                    fence_application=Mock(),
                )
            fence.assert_not_called()
            backup.assert_not_called()
        self.assertTrue(self.lock_is_available_to_another_process())

    def test_prepared_migration_keeps_locks_on_uncertain_backup(self):
        backup_fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, backup_fd)
        deploy = self.root / "deploy.lock"
        deploy.touch(mode=0o600)
        deploy_fd = os.open(deploy, os.O_RDWR)
        self.addCleanup(os.close, deploy_fd)
        release = MigrationRelease("old", "new", "1" * 40, "2" * 40, "3" * 40)
        fence, preflight = Mock(), Mock()
        with (
            patch(
                "migration_operator.run_verified_backup",
                side_effect=BackupOutcomeUnknown("timeout"),
            ),
            patch("migration_operator.run_migration_phase") as migrate,
        ):
            with self.assertRaises(BackupOutcomeUnknown):
                run_prepared_migration(
                    release,
                    Mock(),
                    {},
                    {},
                    {},
                    deploy_lock_fd=deploy_fd,
                    deploy_lock_path=deploy,
                    backup_lock_fd=backup_fd,
                    backup_lock_path=self.lock,
                    backup_executable=self.root / "backup",
                    evidence_directory=self.root,
                    retained_migrators={},
                    verify_approval=Mock(),
                    verify_initial_preflight=Mock(),
                    verify_locked_preflight=Mock(),
                    fence_and_drain=fence,
                    verify_backup_quiescent=Mock(return_value=True),
                    verify_fence_and_backup_binding=preflight,
                    inhibit_restore=Mock(),
                    prepare_restore_runtime=Mock(),
                    fence_application=Mock(),
                )
            fence.assert_called_once()
            preflight.assert_not_called()
            migrate.assert_not_called()
        self.assertFalse(self.lock_is_available_to_another_process())
        self.assertNotEqual(
            subprocess.run(
                ["flock", "-n", str(deploy), "true"], capture_output=True, check=False
            ).returncode,
            0,
        )

    def test_invalid_backup_output_keeps_both_locks_and_stops_migration(self):
        backup_fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, backup_fd)
        deploy = self.root / "deploy.lock"
        deploy.touch(mode=0o600)
        deploy_fd = os.open(deploy, os.O_RDWR)
        self.addCleanup(os.close, deploy_fd)
        helper = self.root / "invalid-backup"
        helper.write_text("#!/usr/bin/python3\nprint('not json')\n")
        helper.chmod(0o700)
        release = MigrationRelease("old", "new", "1" * 40, "2" * 40, "3" * 40)
        binding = Mock()
        with patch("migration_operator.run_migration_phase") as migrate:
            with self.assertRaises(BackupOutcomeUnknown):
                run_prepared_migration(
                    release,
                    Mock(),
                    {},
                    {},
                    {},
                    deploy_lock_fd=deploy_fd,
                    deploy_lock_path=deploy,
                    backup_lock_fd=backup_fd,
                    backup_lock_path=self.lock,
                    backup_executable=helper,
                    evidence_directory=self.root,
                    retained_migrators={},
                    verify_approval=Mock(),
                    verify_initial_preflight=Mock(),
                    verify_locked_preflight=Mock(),
                    fence_and_drain=Mock(),
                    verify_backup_quiescent=Mock(return_value=True),
                    verify_fence_and_backup_binding=binding,
                    inhibit_restore=Mock(),
                    prepare_restore_runtime=Mock(),
                    fence_application=Mock(),
                )
            binding.assert_not_called()
            migrate.assert_not_called()
        self.assertFalse(self.lock_is_available_to_another_process())
        self.assertNotEqual(
            subprocess.run(
                ["flock", "-n", str(deploy), "true"], capture_output=True, check=False
            ).returncode,
            0,
        )

    def test_unconfirmed_backup_quiescence_blocks_migration_and_retains_locks(self):
        backup_fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, backup_fd)
        deploy = self.root / "deploy.lock"
        deploy.touch(mode=0o600)
        deploy_fd = os.open(deploy, os.O_RDWR)
        self.addCleanup(os.close, deploy_fd)
        release = MigrationRelease("old", "new", "1" * 40, "2" * 40, "3" * 40)
        binding, fence = Mock(), Mock()
        with (
            patch("migration_operator.run_verified_backup", return_value={}),
            patch("migration_operator.run_migration_phase") as migrate,
        ):
            with self.assertRaisesRegex(BackupOutcomeUnknown, "quiescence"):
                run_prepared_migration(
                    release,
                    Mock(),
                    {},
                    {},
                    {},
                    deploy_lock_fd=deploy_fd,
                    deploy_lock_path=deploy,
                    backup_lock_fd=backup_fd,
                    backup_lock_path=self.lock,
                    backup_executable=self.root / "backup",
                    evidence_directory=self.root,
                    retained_migrators={},
                    verify_approval=Mock(),
                    verify_initial_preflight=Mock(),
                    verify_locked_preflight=Mock(),
                    fence_and_drain=fence,
                    verify_backup_quiescent=lambda: False,
                    verify_fence_and_backup_binding=binding,
                    inhibit_restore=Mock(),
                    prepare_restore_runtime=Mock(),
                    fence_application=Mock(),
                )
            fence.assert_called_once()
            binding.assert_not_called()
            migrate.assert_not_called()
        self.assertFalse(self.lock_is_available_to_another_process())
        self.assertNotEqual(
            subprocess.run(
                ["flock", "-n", str(deploy), "true"], capture_output=True, check=False
            ).returncode,
            0,
        )

    def test_preflight_failure_blocks_fence_and_backup(self):
        for stage in ("initial", "locked"):
            with self.subTest(stage=stage):
                backup_fd = os.open(self.lock, os.O_RDWR)
                deploy = self.root / "deploy.lock"
                deploy.touch(mode=0o600, exist_ok=True)
                deploy_fd = os.open(deploy, os.O_RDWR)
                fence = Mock()
                initial = (
                    Mock(side_effect=RuntimeError("initial"))
                    if stage == "initial"
                    else Mock()
                )
                locked = (
                    Mock(side_effect=RuntimeError("locked"))
                    if stage == "locked"
                    else Mock()
                )
                release = MigrationRelease("old", "new", "1" * 40, "2" * 40, "3" * 40)
                try:
                    with patch("migration_operator.run_verified_backup") as backup:
                        with self.assertRaisesRegex(RuntimeError, stage):
                            run_prepared_migration(
                                release,
                                Mock(),
                                {},
                                {},
                                {},
                                deploy_lock_fd=deploy_fd,
                                deploy_lock_path=deploy,
                                backup_lock_fd=backup_fd,
                                backup_lock_path=self.lock,
                                backup_executable=self.root / "backup",
                                evidence_directory=self.root,
                                retained_migrators={},
                                verify_approval=Mock(),
                                verify_initial_preflight=initial,
                                verify_locked_preflight=locked,
                                fence_and_drain=fence,
                                verify_backup_quiescent=Mock(return_value=True),
                                verify_fence_and_backup_binding=Mock(),
                                inhibit_restore=Mock(),
                                prepare_restore_runtime=Mock(),
                                fence_application=Mock(),
                            )
                        fence.assert_not_called()
                        backup.assert_not_called()
                        if stage == "initial":
                            locked.assert_not_called()
                finally:
                    os.close(backup_fd)
                    os.close(deploy_fd)

    def test_preflight_precedes_fence_and_backup_binding_follows_it(self):
        backup_fd = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, backup_fd)
        deploy = self.root / "deploy.lock"
        deploy.touch(mode=0o600)
        deploy_fd = os.open(deploy, os.O_RDWR)
        self.addCleanup(os.close, deploy_fd)
        release = MigrationRelease("old", "new", "1" * 40, "2" * 40, "3" * 40)
        events = []
        evidence = {"snapshot": "a" * 64}

        def verify_locked():
            self.assertFalse(self.lock_is_available_to_another_process())
            events.append("locked_preflight")

        def make_backup(*_args, **_kwargs):
            events.append("backup")
            return evidence

        def run_phase(*_args, **kwargs):
            events.append("migration")
            kwargs["prepare_restore_runtime"]("new")

        with (
            patch("migration_operator.run_verified_backup", side_effect=make_backup),
            patch("migration_operator.run_migration_phase", side_effect=run_phase),
        ):
            result = run_prepared_migration(
                release,
                Mock(),
                {},
                {},
                {},
                deploy_lock_fd=deploy_fd,
                deploy_lock_path=deploy,
                backup_lock_fd=backup_fd,
                backup_lock_path=self.lock,
                backup_executable=self.root / "backup",
                evidence_directory=self.root,
                retained_migrators={},
                verify_approval=lambda: events.append("approval"),
                verify_initial_preflight=lambda: events.append("initial_preflight"),
                verify_locked_preflight=verify_locked,
                fence_and_drain=lambda: events.append("fence"),
                verify_backup_quiescent=lambda: (
                    events.append("backup_quiescent") or True
                ),
                verify_fence_and_backup_binding=lambda backup: events.append(
                    "fenced_backup" if backup is evidence else "wrong_backup"
                ),
                inhibit_restore=Mock(),
                prepare_restore_runtime=lambda _schema, backup: events.append(
                    "runtime" if backup is evidence else "wrong_backup"
                ),
                fence_application=Mock(),
            )
        self.assertIs(result, evidence)
        self.assertEqual(
            events,
            [
                "approval",
                "initial_preflight",
                "locked_preflight",
                "fence",
                "backup",
                "backup_quiescent",
                "fenced_backup",
                "migration",
                "runtime",
            ],
        )
