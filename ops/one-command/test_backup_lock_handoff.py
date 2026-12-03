"""Exercise the backup lock preamble in separate processes, without backup access."""

import fcntl
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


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
