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

    def test_backend_worker_gate_checks_images_health_and_worker_start(self):
        names = {"backend": "backend", "worker": "worker", "redis": "redis"}
        expected = {name: {"id": name + "-image"} for name in ("backend", "worker")}
        rows = [{"Name": "/" + name, "Image": name + "-image", "State": {"Running": True},
                 "RestartCount": 0} for name in ("backend", "worker")]
        process = subprocess.CompletedProcess([], 0, stdout=b"Starting worker for", stderr=b"")
        with (patch.object(release, "inspect", return_value=rows),
              patch.object(release, "docker", side_effect=[b'{"status":"ok","environment":"production"}', b"1"]),
              patch.object(release.subprocess, "run", return_value=process)):
            release.wait_backend_worker({"containers": names}, expected)
        rows[0]["Image"] = "unexpected"
        with (patch.object(release, "inspect", return_value=rows),
              patch.object(release.time, "monotonic", side_effect=[0, 100]),
              self.assertRaisesRegex(RuntimeError, "backend is not ready")):
            release.wait_backend_worker({"containers": names}, expected)

    def test_failed_backend_or_worker_readiness_does_not_switch_frontend(self):
        expected = {name: {"id": name} for name in release.SERVICES}
        with (patch.object(release, "compose") as compose,
              patch.object(release, "wait_backend_worker", side_effect=RuntimeError("not ready"))):
            with self.assertRaisesRegex(RuntimeError, "not ready"):
                release.switch({}, "/candidate.yaml", expected)
            compose.assert_called_once_with({}, "/candidate.yaml", "up", "-d", "--no-deps",
                                            "--no-build", "backend", "worker", timeout=150)

    def test_rollback_uses_only_approved_images_and_checks_runtime(self):
        old = {name: {"tag": name + ":old", "id": "expected"} for name in release.SERVICES}
        stable = {"postgres": ["container", "image", "time"]}
        with (patch.object(release, "images") as pins,
              patch.object(release, "compose") as compose,
              patch.object(release, "wait_backend_worker") as ready,
              patch.object(release, "wait_smoke") as smoke):
            release.restore_application({}, "/exact/old.yaml", old, stable)
            pins.assert_called_once_with(old)
            self.assertEqual(compose.call_args_list, [
                unittest.mock.call({}, "/exact/old.yaml", "up", "-d", "--no-deps", "--no-build",
                                   "backend", "worker", timeout=150),
                unittest.mock.call({}, "/exact/old.yaml", "up", "-d", "--no-deps", "--no-build",
                                   "frontend", timeout=150),
            ])
            ready.assert_called_once_with({}, old)
            smoke.assert_called_once_with({}, old, stable)
            compose.reset_mock()
            pins.side_effect = RuntimeError("rollback image changed")
            with self.assertRaisesRegex(RuntimeError, "rollback image changed"):
                release.restore_application({}, "/exact/old.yaml", old, stable)
            compose.assert_not_called()


def load_tests(loader, tests, pattern):
    """The release CI selects this filename, so include migration safety tests too."""
    if pattern == "test_release.py":
        import test_backup_lock_handoff
        import test_migration_release

        tests.addTests(loader.loadTestsFromModule(test_backup_lock_handoff))
        tests.addTests(loader.loadTestsFromModule(test_migration_release))
    return tests
