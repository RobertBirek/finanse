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

from migration_operator import BackupOutcomeUnknown, run_verified_backup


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
        with self.assertRaisesRegex(RuntimeError, "evidence is invalid"):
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
