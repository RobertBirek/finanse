"""Test the fail-closed decisions without a production daemon."""
import importlib.machinery
import importlib.util
import io
import json
import subprocess
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader("finanse_release", str(Path(__file__).with_name("finanse-release")))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
release = importlib.util.module_from_spec(spec)
loader.exec_module(release)


class ReleaseTests(unittest.TestCase):
    def test_backup_preflight_checks_script_and_its_git_checkout_without_running_backup(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            runtime = directory / "runtime"
            script = runtime / "ops/backup.sh"
            script.parent.mkdir(parents=True)
            (directory / "Makefile").write_text(f"backup:\n\t@/bin/bash '{script}'\n")
            with self.assertRaisesRegex(RuntimeError, "missing or unreadable"):
                release.check_backup_runtime(directory)

            script.write_text(f"touch '{directory / 'backup-ran'}'\n")
            with self.assertRaisesRegex(RuntimeError, "no usable Git checkout"):
                release.check_backup_runtime(directory)

            subprocess.run(["git", "init", "-q", str(runtime)], check=True)
            with self.assertRaisesRegex(RuntimeError, "no usable Git checkout"):
                release.check_backup_runtime(directory)
            subprocess.run(
                ["git", "-C", str(runtime), "-c", "user.name=Test", "-c",
                 "user.email=test@example.test", "commit", "-qm", "test", "--allow-empty"], check=True,
            )
            release.check_backup_runtime(directory)
            self.assertFalse((directory / "backup-ran").exists())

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
