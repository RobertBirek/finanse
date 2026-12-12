"""Test the fail-closed decisions without a production daemon."""
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader("finanse_release", str(Path(__file__).with_name("finanse-release")))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
release = importlib.util.module_from_spec(spec)
loader.exec_module(release)

GATES = ["external_configuration_scope_review", "approval", "ci_build", "verify_release", "backup_restore",
         "fenced_retention", "rollback_compatibility", "runtime"]


class ReleaseTests(unittest.TestCase):
    def test_backup_deadline_covers_each_restore_and_cleanup(self):
        with TemporaryDirectory() as tmp:
            destination = Path(tmp)
            for runtime, phases in ((None, 2), (Path("/candidate"), 3)):
                with patch.object(release, "run", return_value=b'{"snapshot":"test"}') as run:
                    result = release.backup_and_restore("/helper", "rev", "schema", destination, runtime)
                args = ["/helper", "rev", "schema", tmp]
                if runtime:
                    args.append(str(runtime))
                run.assert_called_once_with(*args, timeout=phases * (7200 + 300))
                self.assertEqual(result["snapshot"], "test")

    def test_interrupted_rehearsal_reports_last_phase(self):
        with TemporaryDirectory() as tmp:
            destination = Path(tmp)
            marker = destination / "backup-restore.stage"
            for phase in ("backup", "restore", "restore-candidate"):
                marker.write_text(phase + "\n")
                for failure in (RuntimeError("exit 124"), subprocess.TimeoutExpired("/helper", 123)):
                    with (patch.object(release, "run", side_effect=failure),
                          self.assertRaisesRegex(RuntimeError, f"stopped during {phase}:")):
                        release.backup_and_restore("/helper", "rev", "schema", destination, Path("/candidate"))

    def test_incomplete_or_failed_ci_never_downloads(self):
        rev = "a" * 40
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            token = root / "token"
            token.write_text("a" * 20)
            token.chmod(0o600)
            for status, conclusion, expected in (("queued", "", "waiting_for_ci"),
                                                  ("completed", "failure", "ci_failed")):
                row = {"databaseId": 10, "headSha": rev, "status": status, "conclusion": conclusion}
                with (patch.object(release, "trusted", side_effect=Path),
                      patch.object(release, "run", return_value=json.dumps([row])) as gh,
                      self.assertRaises(release.CIUnavailable) as stopped):
                    release.artifact("repo", rev, root, token, root)
                self.assertEqual(stopped.exception.status, expected)
                self.assertEqual(gh.call_count, 1)
                self.assertFalse((root / "artifact-cache").exists())

    def test_interrupted_download_then_resume_and_reject_wrong_zip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid = root / "fixture.zip"
            with zipfile.ZipFile(valid, "w") as fixture:
                fixture.writestr("manifest.json", "{}")
                fixture.writestr("images.tar.gz", "images")
            payload = valid.read_bytes()
            cache = root / "cache"

            def download(*_args, stdout, **_kwargs):
                stdout.write(payload)
                return subprocess.CompletedProcess([], 0)

            def prepare(number, digest):
                unpacked = root / str(number)
                unpacked.mkdir()
                release.cached_package(cache, "repo", 42, digest, len(payload), {}, unpacked)
                self.assertEqual((unpacked / "images.tar.gz").read_bytes(), b"images")

            with (patch.object(release.subprocess, "run", side_effect=subprocess.TimeoutExpired("gh", 10)),
                  self.assertRaises(subprocess.TimeoutExpired)):
                prepare(0, release.sha(valid))
            self.assertFalse((cache / "artifact.zip").exists())
            with patch.object(release.subprocess, "run", side_effect=download) as gh:
                prepare(1, release.sha(valid))
                prepare(2, release.sha(valid))
                gh.assert_called_once()
                with self.assertRaisesRegex(RuntimeError, "digest or size mismatch"):
                    prepare(3, "0" * 64)
            self.assertEqual(release.sha(cache / "artifact.zip"), release.sha(valid))

    def test_approval_clock_survives_replanning_only_for_identical_inputs(self):
        plan = {"status": "awaiting_approval", "artifact": 10}
        with TemporaryDirectory() as tmp, patch.object(release, "private_file", side_effect=Path):
            path = Path(tmp) / "plan.json"
            release.save(path, {**plan, "ready_since": "2026-01-01T00:00:00+00:00"})
            release.save_prepared_plan(path, dict(plan))
            self.assertEqual(release.read(path)["ready_since"], "2026-01-01T00:00:00+00:00")
            release.save_prepared_plan(path, {**plan, "artifact": 11})
            self.assertNotEqual(release.read(path)["ready_since"], "2026-01-01T00:00:00+00:00")
            release.save_prepared_plan(path, {"status": "blocked"})
            self.assertNotIn("ready_since", release.read(path))

    def test_prepared_plan_rejects_replaced_artifact_and_changed_baseline(self):
        rev = "a" * 40
        with TemporaryDirectory() as tmp, patch.object(release, "private_file", side_effect=Path):
            root, cfg = Path(tmp), {"state": tmp}
            release.save(root / "active.json", {"revision": "old"})
            packet = {"candidate": rev, "status": "awaiting_approval", "artifact": {"artifact_id": 41},
                      "baseline_sha256": release.sha(root / "active.json"),
                      "controller_sha256": release.sha(release.__file__)}
            release.save(root / f"plan-{rev}.json", packet)
            release.save(root / "provenance.json", packet["artifact"])
            release.require_prepared_release(cfg, rev, root, None)
            release.save(root / "provenance.json", {"artifact_id": 42})
            with self.assertRaisesRegex(RuntimeError, "Prepared inputs changed"):
                release.require_prepared_release(cfg, rev, root, None)
            release.save(root / "provenance.json", packet["artifact"])
            release.save(root / "active.json", {"revision": "new"})
            with self.assertRaisesRegex(RuntimeError, "Prepared inputs changed"):
                release.require_prepared_release(cfg, rev, root, None)

    def test_status_distinguishes_stopped_rollback_and_pending_recovery(self):
        rev = "b" * 40
        with (TemporaryDirectory() as tmp, patch.object(release, "trusted", side_effect=Path),
              patch.object(release, "private_file", side_effect=Path)):
            root, cfg = Path(tmp), {"state": tmp}
            release.save(root / "active.json", {"revision": "old"})
            for stage, status in (("backup_restore", "stopped"), ("rolled_back", "rolled_back")):
                with (self.assertRaises(RuntimeError),
                      release.record_attempt(root / f"attempt-{rev}.json", rev, "now", 3,
                                             release.time.monotonic()) as (record, _)):
                    record(stage)
                    raise RuntimeError("an internal detail that should stay private")
                report = release.release_status(cfg, rev)
                self.assertEqual((report["status"], report["stage"]), (status, stage))
                self.assertNotIn("internal detail", json.dumps(report))
            release.save(release.recovery_journal(cfg), {"candidate": rev})
            self.assertEqual(release.release_status(cfg, rev)["status"], "recovery_required")

    def test_plan_reports_legacy_scope_before_any_runtime_operation(self):
        previous, candidate = "a" * 40, "b" * 40
        baseline = {"revision": previous, "schema": "head", "images": {}}
        metadata = {"revision": candidate, "schema": "head", "images": {"frontend": {"id": "test"}}}
        config = {"state": "/state", "github": "repo", "github_token_file": "/token"}
        with (patch.object(release, "trusted", side_effect=Path),
              patch.object(release, "sha", return_value="pin"),
              patch.object(release, "read", return_value=baseline),
              patch.object(release, "assert_scope",
                           side_effect=[True, RuntimeError("Manual release required for backend/requirements.txt")]),
              patch.object(release, "artifact", return_value=(metadata, Path("/archive"), 42)),
              patch.object(release, "verify_archive"),
              patch.object(release, "docker") as docker):
            result = release.plan_release(config, candidate, Path("/artifact"))
        self.assertEqual(result["action"], "operator_review")
        self.assertEqual(result["images"], metadata["images"])
        self.assertEqual(result["rollback_revision"], previous)
        self.assertIn("Manual release required for backend/requirements.txt", result["blockers"])
        docker.assert_not_called()

    def test_single_operator_plan_keeps_production_reads_behind_confirmation(self):
        previous, candidate = "a" * 40, "b" * 40
        baseline = {"revision": previous, "schema": "head", "images": {}}
        metadata = {"revision": candidate, "schema": "head", "images": {}}
        config = {"state": "/state", "github": "repo", "github_token_file": "/token"}
        desc = {"caddy_config_sha256": "1" * 64}
        with (patch.object(release, "trusted", side_effect=Path),
              patch.object(release, "single_operator_receipt_inputs"),
              patch.object(release, "sha", return_value="pin"),
              patch.object(release, "read", return_value=baseline),
              patch.object(release, "read_preflight_descriptor", return_value=desc),
              patch.object(release, "assert_scope", return_value=True),
              patch.object(release, "artifact", return_value=(metadata, Path("/archive"), 42)),
              patch.object(release, "verify_archive"),
              patch.object(release, "require_feature_plan"),
              patch.object(release, "run_locked_preflight") as preflight,
              patch.object(release, "docker") as docker):
            result = release.plan_release(config, candidate, Path("/artifact"), ("/descriptor", "2" * 64))
        self.assertEqual(result["action"], "operator_approval")
        self.assertEqual(result["preflight_descriptor_sha256"], "2" * 64)
        docker.assert_not_called()
        preflight.assert_not_called()

    def test_classifier_dependency_gate_reaches_controller(self):
        path = Path(__file__).resolve().parents[1] / "release_preflight_policy.py"
        spec = importlib.util.spec_from_file_location("release_contract_policy", path)
        assert spec and spec.loader
        policy = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: policy}):
            spec.loader.exec_module(policy)
        candidate, previous = "a" * 40, "b" * 40
        ids = {service: "sha256:" + "c" * 64 for service in release.SERVICES}
        revisions = dict.fromkeys(release.SERVICES, previous)
        facts = policy.ReleaseFacts(
            candidate=candidate, service_revisions=revisions, image_ids=ids,
            changed_paths={service: ("backend/requirements.txt", "frontend/package-lock.json")
                           for service in release.SERVICES},
            schema_heads=("head",), lineage={"head": None},
            compose_up_flags=policy.STAGE_FLAGS, ancestry_ok=True,
            historical_migration_changed=False,
        )
        decision = policy.classify(facts)
        self.assertEqual(decision.action, "app_only")
        report = {"report_version": 2, "candidate": candidate, "action": decision.action,
                  "reason_codes": list(decision.reason_codes),
                  "pending_migrations": list(decision.pending_migrations),
                  "required_gates": list(decision.required_gates),
                  "schema_from": "head", "schema_to": "head",
                  "checker_bundle_sha256": "bundle", "toolchain_sha256": "chain",
                  "review_scope_sha256": "scope", "service_revisions": revisions,
                  "image_ids": ids}
        baseline = {"revision": previous, "schema": "head",
                    "images": {name: {"id": value} for name, value in ids.items()}}
        args = (report, candidate, baseline, "bundle", "chain", "scope")
        with self.assertRaisesRegex(RuntimeError, "Pinned restore runtime required"):
            release.require_locked_preflight(*args)
        release.require_locked_preflight(*args, runtime_configured=True)
        report["required_gates"].append("future_gate")
        with self.assertRaisesRegex(RuntimeError, "Unsupported release preflight gate"):
            release.require_locked_preflight(*args, runtime_configured=True)

    def test_locked_preflight_binds_candidate_schema_pins_and_all_live_services(self):
        candidate, previous = "a" * 40, "b" * 40
        baseline = {"revision": previous, "schema": "schema1", "images": {
            s: {"id": "sha256:" + str(i) * 64} for i, s in enumerate(release.SERVICES, 1)}}
        report = {"report_version": 2, "candidate": candidate, "action": "app_only",
                  "reason_codes": [], "pending_migrations": [], "required_gates": GATES, "schema_from": "schema1",
                  "schema_to": "schema1", "checker_bundle_sha256": "bundle",
                  "toolchain_sha256": "toolchain", "review_scope_sha256": "scope",
                  "service_revisions": {s: previous for s in release.SERVICES},
                  "image_ids": {s: baseline["images"][s]["id"] for s in release.SERVICES}}
        release.require_locked_preflight(report, candidate, baseline, "bundle", "toolchain", "scope")
        for field, value in (("candidate", previous), ("action", "blocked"),
                             ("pending_migrations", ["migration"]), ("schema_to", "schema2"),
                             ("checker_bundle_sha256", "other"), ("toolchain_sha256", "other"),
                             ("review_scope_sha256", None), ("reason_codes", ["drift"]),
                             ("required_gates", ["rebuild_and_verify_runtime"])):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                release.require_locked_preflight({**report, field: value}, candidate, baseline,
                                                 "bundle", "toolchain", "scope")
        for field in ("service_revisions", "image_ids"):
            changed = dict(report[field]); changed["worker"] = "unexpected"
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "baseline mismatch"):
                release.require_locked_preflight({**report, field: changed}, candidate, baseline,
                                                 "bundle", "toolchain", "scope")

    def test_locked_preflight_runs_pinned_launcher_with_clean_environment_and_checks_output(self):
        candidate, previous = "a" * 40, "b" * 40
        baseline = {"revision": previous, "schema": "schema1", "override": "/release.yaml",
                    "images": {s: {"id": s + "-id"} for s in release.SERVICES}}
        desc = {k: "/private/" + k for k in ("python", "bundle", "toolchain", "approval", "inventory",
                                                "scope", "review_report", "readiness_report", "repository",
                                                "external_review", "external_report", "verifier",
                                                "feature_plan", "postflight_tool")}
        desc.update({k: "1" * 64 for k in ("python_sha256", "launcher_sha256", "bundle_sha256",
                                           "toolchain_sha256", "inventory_sha256", "scope_sha256",
                                           "external_review_sha256", "verifier_sha256", "feature_plan_sha256",
                                           "postflight_tool_sha256")})
        desc["postgres_service"] = "postgres"
        cfg = {"compose": ["/base.yaml", "/prod.yaml"], "active_release": "/active.json",
               "project": "finanse", "env_file": "/private/env"}
        report = {"report_version": 2, "candidate": candidate, "action": "app_only",
                  "reason_codes": [], "pending_migrations": [], "required_gates": GATES, "schema_from": "schema1",
                  "schema_to": "schema1", "checker_bundle_sha256": "1" * 64,
                  "toolchain_sha256": "1" * 64, "review_scope_sha256": "1" * 64,
                  "service_revisions": {s: previous for s in release.SERVICES},
                  "image_ids": {s: s + "-id" for s in release.SERVICES}}
        with (patch.object(release, "trusted", side_effect=lambda p, *args: Path(p)),
              patch.object(release, "private_file", side_effect=lambda p: Path(p)),
              patch.object(release, "sha", return_value="1" * 64),
              patch.object(release, "read", return_value=desc),
              patch.object(release, "require_external_review"),
              patch.object(release, "run", return_value=json.dumps(report).encode()) as run):
            self.assertEqual(release.run_locked_preflight(cfg, candidate, baseline, {}, "/descriptor", "1" * 64), report)
            args, kwargs = run.call_args
            self.assertEqual(args[:5], (desc["python"], "-I", "-S", "-B", desc["bundle"] + "/preflight_launcher.py"))
            self.assertEqual(kwargs["env"], {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})
            self.assertEqual([args[i + 1] for i, x in enumerate(args) if x == "--compose-file"],
                             ["/base.yaml", "/prod.yaml", "/release.yaml"])
            run.return_value = b'{"action":"blocked"}'
            with self.assertRaises(RuntimeError):
                release.run_locked_preflight(cfg, candidate, baseline, {}, "/descriptor", "1" * 64)

    def test_external_review_binds_candidate_inventory_images_and_report(self):
        candidate = {"images": {s: {"id": s + "-id"} for s in release.SERVICES}}
        desc = {"external_review": "/review", "external_review_sha256": "1" * 64,
                "external_report": "/report", "inventory_sha256": "2" * 64}
        review = {"version": 1, "candidate": "a" * 40, "inventory_sha256": "2" * 64,
                  "image_ids": {s: s + "-id" for s in release.SERVICES},
                  "result": "accepted_no_open_critical_or_important", "report_sha256": "1" * 64}
        with (patch.object(release, "trusted", side_effect=lambda p, *args: Path(p)),
              patch.object(release, "private_file", side_effect=lambda p: Path(p)),
              patch.object(release, "sha", return_value="1" * 64),
              patch.object(release, "read", return_value=review)):
            release.require_external_review(desc, "a" * 40, candidate)
            review["image_ids"]["worker"] = "different"
            with self.assertRaisesRegex(RuntimeError, "External review mismatch"):
                release.require_external_review(desc, "a" * 40, candidate)

    def test_single_operator_uses_pinned_ingress_and_detects_drift(self):
        caddy_id, frontend_id, backend_id, network_id = (x * 64 for x in "abcd")
        plan = {"frontend_container": "frontend", "backend_container": "backend", "caddy_id": caddy_id,
                "ingress_network_name": "finanse_ingress", "ingress_network_id": network_id}
        config_sha = "1" * 64
        desc = {"caddy_config_sha256": config_sha}
        containers = [{"Name": "/" + name, "Id": identifier, "State": {"Running": True}}
                      for name, identifier in (("backend", backend_id), ("caddy", caddy_id),
                                               ("frontend", frontend_id))]
        network = {"Id": network_id, "Name": "finanse_ingress",
                   "Containers": {caddy_id: {"IPv4Address": "192.0.2.1/24"}, frontend_id: {}}}
        dns = b"192.0.2.1 STREAM caddy\n192.0.2.1 DGRAM caddy\n"
        pin = f"{config_sha}  /etc/caddy/Caddyfile\n".encode()
        with patch.object(release, "inspect", return_value=containers):
            for result, expected in (
                ((json.dumps([network]).encode(), dns, pin), None),
                ((json.dumps([network]).encode(), dns + b"192.0.2.2 STREAM caddy\n", pin), "Caddy DNS mismatch"),
                ((json.dumps([network]).encode(), dns, b"wrong"), "Caddy configuration changed"),
                ((json.dumps([{**network, "Containers": {**network["Containers"], backend_id: {}}}]).encode(),),
                 "Ingress network membership mismatch"),
            ):
                with self.subTest(expected=expected), patch.object(release, "docker", side_effect=result):
                    if expected:
                        with self.assertRaisesRegex(RuntimeError, expected):
                            release.verify_ingress_configuration(desc, plan)
                    else:
                        self.assertEqual(release.verify_ingress_configuration(desc, plan), {
                            "caddy_id": caddy_id, "ingress_network_id": network_id, "caddy_config_sha256": config_sha})

    def test_feature_plan_binds_scope_images_and_independent_synthetic_evidence(self):
        candidate_sha, previous = "a" * 40, "b" * 40
        candidate = {"images": {s: {"id": "sha256:" + str(i) * 64}
                                for i, s in enumerate(release.SERVICES, 1)}}
        image_ids = {s: candidate["images"][s]["id"] for s in release.SERVICES}
        with TemporaryDirectory() as tmp:
            root = Path(tmp); evidence_path = root / "evidence.json"; plan_path = root / "plan.json"
            evidence = {"version": 1, "candidate": candidate_sha, "image_ids": image_ids, "ci_run": 42,
                        "checks": {"reports_browser_rendered": True, "session_revoked": True,
                                   "browser_isolated": True, "ingress_synthetic": True}}
            evidence_path.write_text(json.dumps(evidence))
            paths = ["frontend/nginx.conf", "frontend/src/pages/FinanceReports.tsx"]
            plan = {"version": 1, "candidate": candidate_sha, "image_ids": image_ids, "ci_run": 42,
                    "changed_paths": paths, "scope": "reports_ingress_v1", "account_email": "person@example.com",
                    "caddy_id": "c" * 64, "ingress_network_id": "d" * 64,
                    "ingress_network_name": "synthetic_ingress", "backend_container": "backend",
                    "frontend_container": "frontend",
                    "browser_image_id": "sha256:" + "e" * 64, "synthetic_evidence": str(evidence_path),
                    "synthetic_evidence_sha256": release.sha(evidence_path),
                    "browser_security": "container_only_network_none_chromium_sandbox_disabled",
                    "openssl_sha256": "1" * 64, "docker_sha256": "2" * 64, "ca_bundle_sha256": "3" * 64,
                    "review_result": "accepted_no_open_critical_or_important"}
            plan_path.write_text(json.dumps(plan))
            desc = {"feature_plan": str(plan_path), "feature_plan_sha256": release.sha(plan_path)}
            cfg = {"repository": "/repo", "containers": {"backend": "backend", "frontend": "frontend"}}
            with (patch.object(release, "private_file", side_effect=lambda p: Path(p)),
                  patch.object(release, "run", return_value=("\0".join(paths) + "\0").encode())):
                self.assertEqual(release.require_feature_plan(cfg, desc, candidate_sha,
                                                               {"revision": previous}, candidate, 42), plan)
                with self.assertRaisesRegex(RuntimeError, "Feature plan mismatch"):
                    release.require_feature_plan(cfg, desc, candidate_sha,
                                                 {"revision": previous}, candidate, 43)
                with (patch.object(release, "run", return_value=b"backend/requirements.txt\0"),
                      self.assertRaisesRegex(RuntimeError, "source scope mismatch")):
                    release.require_feature_plan(cfg, desc, candidate_sha,
                                                 {"revision": previous}, candidate, 42)
                unsupported = {**plan, "changed_paths": ["backend/requirements.txt"]}
                plan_path.write_text(json.dumps(unsupported))
                desc["feature_plan_sha256"] = release.sha(plan_path)
                with (patch.object(release, "run", return_value=b"backend/requirements.txt\0"),
                      self.assertRaisesRegex(RuntimeError, "Unsupported feature scope")):
                    release.require_feature_plan(cfg, desc, candidate_sha,
                                                 {"revision": previous}, candidate, 42)
                plan_path.write_text(json.dumps({**plan, "synthetic_evidence": None}))
                desc["feature_plan_sha256"] = release.sha(plan_path)
                with self.assertRaisesRegex(RuntimeError, "Invalid synthetic feature evidence path"):
                    release.require_feature_plan(cfg, desc, candidate_sha,
                                                 {"revision": previous}, candidate, 42)
                evidence["checks"]["browser_isolated"] = 1
                evidence_path.write_text(json.dumps(evidence))
                numeric = {**plan, "synthetic_evidence_sha256": release.sha(evidence_path)}
                plan_path.write_text(json.dumps(numeric))
                desc["feature_plan_sha256"] = release.sha(plan_path)
                with self.assertRaisesRegex(RuntimeError, "Synthetic feature evidence mismatch"):
                    release.require_feature_plan(cfg, desc, candidate_sha,
                                                 {"revision": previous}, candidate, 42)
                evidence["checks"]["browser_isolated"] = True
                evidence_path.write_text(json.dumps(evidence))
                plan_path.write_text(json.dumps(plan))
                desc["feature_plan_sha256"] = release.sha(plan_path)
                evidence["checks"]["browser_isolated"] = False
                evidence_path.write_text(json.dumps(evidence))
                with self.assertRaisesRegex(RuntimeError, "evidence changed"):
                    release.require_feature_plan(cfg, desc, candidate_sha,
                                                 {"revision": previous}, candidate, 42)

    def test_reviewed_postflight_requires_exact_non_sensitive_verdict(self):
        candidate_sha = "a" * 40
        candidate = {"images": {s: {"id": "sha256:" + str(i) * 64}
                                for i, s in enumerate(release.SERVICES, 1)}}
        plan = {"candidate": candidate_sha, "browser_image_id": "sha256:" + "e" * 64,
                "caddy_id": "c" * 64, "ingress_network_id": "d" * 64,
                "synthetic_evidence_sha256": "f" * 64, "account_email": "person@example.com",
                "browser_security": "container_only_network_none_chromium_sandbox_disabled",
                "openssl_sha256": "1" * 64, "docker_sha256": "2" * 64, "ca_bundle_sha256": "3" * 64}
        result = {"version": 1, "candidate": candidate_sha,
                  "image_ids": {s: candidate["images"][s]["id"] for s in release.SERVICES},
                  "ci_run": 42, "browser_image_id": plan["browser_image_id"], "caddy_id": plan["caddy_id"],
                  "ingress_network_id": plan["ingress_network_id"],
                  "browser_security": plan["browser_security"],
                  "synthetic_evidence_sha256": plan["synthetic_evidence_sha256"], "session_revoked": True,
                  "checks": {"live_browser_rendered": True, "required_report_requests": True,
                             "ingress_runtime": True, "read_only_proxy": True, "origin_tls_verified": True,
                             "browser_isolated": True, "synthetic_browser_evidence": True}}
        with TemporaryDirectory() as tmp:
            tool = Path(tmp) / "tool.py"
            prefix = "import fcntl,json,os,sys\nx=json.load(sys.stdin)\nos.fstat(x['lock_fd'])\nfcntl.flock(x['lock_fd'],fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
            tool.write_text(prefix + "print(" + repr(json.dumps(result)) + ")\n")
            desc = {"postflight_tool": str(tool), "postflight_tool_sha256": release.sha(tool),
                    "python": str(Path(sys.executable).resolve()),
                    "python_sha256": release.sha(Path(sys.executable).resolve())}
            lock_path = Path(tmp) / "lock"; lock_path.touch()
            actual_sha = release.sha
            def pinned_sha(path):
                return {"/usr/bin/openssl": "1" * 64, "/usr/bin/docker": "2" * 64,
                        "/etc/ssl/certs/ca-certificates.crt": "3" * 64}.get(str(path)) or actual_sha(path)
            with (lock_path.open("r+") as lock,
                  patch.object(release, "trusted", side_effect=lambda p, *args: Path(p)),
                  patch.object(release, "sha", side_effect=pinned_sha),
                  patch.object(release, "docker", return_value=json.dumps([{"Id":plan["browser_image_id"]}]).encode())):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(release.run_reviewed_postflight(desc, plan, candidate, 42, lock.fileno()), result)
                with lock_path.open("r+") as other, self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result["checks"]["browser_isolated"] = 1
                tool.write_text(prefix + "print(" + repr(json.dumps(result)) + ")\n")
                desc["postflight_tool_sha256"] = release.sha(tool)
                with self.assertRaisesRegex(RuntimeError, "result mismatch"):
                    release.run_reviewed_postflight(desc, plan, candidate, 42, lock.fileno())
                result["checks"]["browser_isolated"] = True
                result["session_revoked"] = False
                tool.write_text(prefix + "print(" + repr(json.dumps(result)) + ")\n")
                desc["postflight_tool_sha256"] = release.sha(tool)
                with self.assertRaisesRegex(RuntimeError, "result mismatch"):
                    release.run_reviewed_postflight(desc, plan, candidate, 42, lock.fileno())

    @unittest.skipUnless(__import__("os").geteuid() == 0, "trusted production paths require root")
    def test_locked_preflight_executes_a_pinned_fake_launcher(self):
        candidate_sha, previous = "a" * 40, "b" * 40
        baseline = {"revision": previous, "schema": "schema1", "override": "/release.yaml",
                    "images": {s: {"id": s + "-id"} for s in release.SERVICES}}
        candidate = {"images": {s: {"id": s + "-new"} for s in release.SERVICES}}
        pins = "1" * 64
        report = {"report_version": 2, "candidate": candidate_sha, "action": "app_only",
                  "reason_codes": [], "pending_migrations": [], "required_gates": GATES, "schema_from": "schema1",
                  "schema_to": "schema1", "checker_bundle_sha256": pins, "toolchain_sha256": pins,
                  "review_scope_sha256": pins, "service_revisions": {s: previous for s in release.SERVICES},
                  "image_ids": {s: s + "-id" for s in release.SERVICES}}
        with TemporaryDirectory(dir="/root") as tmp:
            root = Path(tmp); bundle = root / "bundle"; bundle.mkdir(mode=0o700)
            launcher = bundle / "preflight_launcher.py"
            launcher.write_text("import json\nprint(" + repr(json.dumps(report)) + ")\n")
            launcher.chmod(0o600)
            external_report = root / "external-report"; external_report.write_text("reviewed")
            external_report.chmod(0o600)
            review = {"version": 1, "candidate": candidate_sha, "inventory_sha256": pins,
                      "image_ids": {s: s + "-new" for s in release.SERVICES},
                      "result": "accepted_no_open_critical_or_important", "report_sha256": release.sha(external_report)}
            external_review = root / "external-review"; external_review.write_text(json.dumps(review)); external_review.chmod(0o600)
            python = Path(sys.executable).resolve()
            desc = {k: str(root / k) for k in ("toolchain", "approval", "inventory", "scope", "review_report",
                                                "readiness_report", "repository")}
            desc.update({"python": str(python), "python_sha256": release.sha(python), "bundle": str(bundle),
                         "launcher_sha256": release.sha(launcher), "bundle_sha256": pins, "toolchain_sha256": pins,
                         "inventory_sha256": pins, "scope_sha256": pins, "postgres_service": "postgres",
                         "external_review": str(external_review), "external_review_sha256": release.sha(external_review),
                         "external_report": str(external_report), "verifier": str(root / "verifier"),
                         "verifier_sha256": pins, "feature_plan": str(root / "feature-plan"),
                         "feature_plan_sha256": pins, "postflight_tool": str(root / "postflight"),
                         "postflight_tool_sha256": pins})
            descriptor = root / "descriptor"; descriptor.write_text(json.dumps(desc)); descriptor.chmod(0o600)
            cfg = {"compose": ["/base.yaml", "/prod.yaml"], "active_release": "/active.json",
                   "project": "finanse", "env_file": "/private/env"}
            self.assertEqual(release.run_locked_preflight(cfg, candidate_sha, baseline, candidate,
                                                          descriptor, release.sha(descriptor)), report)
            for key in ("external_review", "external_review_sha256", "external_report"):
                del desc[key]
            receipt = Path(desc["approval"])
            receipt_inputs = {"version": 2, "bundle_sha256": pins, "toolchain_sha256": pins,
                              "review_scope_sha256": pins, "isolated_readiness": {}}
            receipt.write_text(json.dumps(receipt_inputs))
            receipt.chmod(0o600)
            desc.update({"caddy_config_sha256": pins, "approval_sha256": release.sha(receipt)})
            descriptor.write_text(json.dumps(desc))
            launcher.write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "receipt = Path(sys.argv[sys.argv.index('--approval') + 1])\n"
                "scratch = Path(sys.argv[sys.argv.index('--scratch-directory') + 1])\n"
                "assert scratch.is_dir() and not list(scratch.iterdir())\n"
                "assert receipt.parent == scratch.parent\n"
                "assert json.loads(receipt.read_text())['operator_reference'] == "
                "'synthetic tester confirmed exact inputs'\n"
                "print(" + repr(json.dumps(report)) + ")\n"
            )
            desc["launcher_sha256"] = release.sha(launcher)
            descriptor.write_text(json.dumps(desc))
            with self.assertRaisesRegex(RuntimeError, "requires confirmation"):
                release.run_locked_preflight(cfg, candidate_sha, baseline, candidate, descriptor,
                                             release.sha(descriptor))
            confirmed = {"operator_reference": "synthetic tester confirmed exact inputs"}
            self.assertEqual(release.run_locked_preflight(cfg, candidate_sha, baseline, candidate,
                                                          descriptor, release.sha(descriptor), **confirmed), report)
            launcher.write_text("print('tampered')\n")
            with self.assertRaisesRegex(RuntimeError, "launcher or runtime changed"):
                release.run_locked_preflight(cfg, candidate_sha, baseline, candidate, descriptor,
                                             release.sha(descriptor), **confirmed)
            receipt.write_text("changed")
            with self.assertRaisesRegex(RuntimeError, "Preflight receipt inputs changed"):
                release.run_locked_preflight(cfg, candidate_sha, baseline, candidate, descriptor,
                                             release.sha(descriptor), **confirmed)
            desc["external_report"] = str(external_report)
            descriptor.write_text(json.dumps(desc))
            with self.assertRaisesRegex(RuntimeError, "Invalid preflight descriptor"):
                release.read_preflight_descriptor(descriptor, release.sha(descriptor))

    def test_preflight_failure_under_lock_prevents_any_docker_mutation(self):
        candidate_sha, previous = "a" * 40, "b" * 40
        baseline = {"revision": previous, "schema": "schema1"}
        candidate = {"schema": "schema1", "images": {s: {"id": s} for s in release.SERVICES}}
        with TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "deploy.lock"
            lock_path.touch()
            cfg = {"state": tmp, "lock": str(lock_path), "github": "repo", "github_token_file": "/token"}
            def blocked_under_lock(*args, operator_reference):
                self.assertIn(f"{candidate_sha} {'1' * 64}", operator_reference)
                with lock_path.open("r+") as other, self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                raise RuntimeError("blocked preflight")
            with (patch.object(release, "trusted", side_effect=lambda p, *args: Path(p)),
                  patch.object(release, "read", return_value=baseline),
                  patch.object(release, "assert_scope", return_value=True),
                  patch.object(release, "artifact", return_value=(candidate, Path("/archive"), 1)),
                  patch.object(release, "verify_archive"),
                  patch.object(release, "read_preflight_descriptor",
                               return_value={"caddy_config_sha256": "2" * 64}),
                  patch.object(release, "single_operator_receipt_inputs"),
                  patch.object(release, "require_external_review") as external_review,
                  patch.object(release, "require_feature_plan", return_value={}),
                  patch.object(release, "require_postflight_tool"),
                  patch.object(release, "run_locked_preflight", side_effect=blocked_under_lock),
                  patch.object(release, "docker") as docker,
                  patch.object(release, "production_matches") as production,
                  patch("builtins.input", return_value=candidate_sha) as confirm,
                  patch("builtins.print")):
                with self.assertRaisesRegex(RuntimeError, "Release not approved"):
                    release.release(cfg, candidate_sha, Path(tmp), (Path("/descriptor"), "1" * 64))
                confirm.return_value = f"{candidate_sha} {'1' * 64}"
                with self.assertRaisesRegex(RuntimeError, "blocked preflight"):
                    release.release(cfg, candidate_sha, Path(tmp), (Path("/descriptor"), "1" * 64))
                external_review.assert_not_called()
                docker.assert_not_called()
                production.assert_not_called()

    def test_image_verification_requires_rendered_users_image_ids_and_cleanup(self):
        candidate = {"revision": "a" * 40, "images": {
            s: {"id": s + "-id", "tag": s + ":tag"} for s in release.SERVICES}}
        rendered = {"services": {s: {"user": "10001:10002"} for s in ("backend", "worker")}}
        desc = {"verifier": "/verifier", "python": "/python", "verifier_sha256": "1" * 64,
                "python_sha256": "1" * 64}
        report = {"passed": True, "revision": candidate["revision"], "services": {
            s: {"image_id": s + "-id", "image_tag": s + ":tag", "uid": 10001, "gid": 10002, "files_read": 1,
                "module": "app.main" if s == "backend" else "app.worker", "cleanup": {"absent": True}}
            for s in ("backend", "worker")}}
        with (TemporaryDirectory() as tmp,
              patch.object(release, "trusted", side_effect=lambda p, *args: Path(p)),
              patch.object(release, "sha", return_value="1" * 64),
              patch.object(release, "run", return_value=json.dumps(report).encode())):
            release.verify_reviewed_images(desc, candidate, rendered, Path(tmp))
            report["services"]["worker"]["cleanup"]["absent"] = False
            with (patch.object(release, "run", return_value=json.dumps(report).encode()),
                  self.assertRaisesRegex(RuntimeError, "cleanup mismatch")):
                release.verify_reviewed_images(desc, candidate, rendered, Path(tmp))
            rendered["services"]["worker"]["user"] = "0:0"
            with self.assertRaisesRegex(RuntimeError, "numeric and non-root"):
                release.verify_reviewed_images(desc, candidate, rendered, Path(tmp))

    def test_failed_image_verification_stops_before_backup_and_switch(self):
        candidate_sha, previous = "a" * 40, "b" * 40
        candidate = {"revision": candidate_sha, "schema": "schema1",
                     "images": {s: {"id": s} for s in release.SERVICES}}
        with TemporaryDirectory() as tmp:
            root = Path(tmp); lock_path = root / "deploy.lock"; lock_path.touch()
            override = root / "old.yaml"; override.write_text("old")
            baseline = {"revision": previous, "schema": "schema1", "override": str(override),
                        "images": candidate["images"]}
            cfg = {"state": tmp, "lock": str(lock_path), "github": "repo", "github_token_file": "/token",
                   "env_file": "/private/env", "backup_restore": "/backup"}
            with ExitStack() as stack:
                for ctx in (patch.object(release, "trusted", side_effect=lambda p, *args: Path(p)),
                  patch.object(release, "read", return_value=baseline),
                  patch.object(release, "assert_scope", return_value=True),
                  patch.object(release, "artifact", return_value=(candidate, Path("/archive"), 1)),
                  patch.object(release, "verify_archive"),
                  patch.object(release, "read_preflight_descriptor", return_value={}),
                  patch.object(release, "require_external_review"),
                  patch.object(release, "require_feature_plan", return_value={}),
                  patch.object(release, "require_postflight_tool"),
                  patch.object(release, "run_locked_preflight", return_value={}),
                  patch.object(release, "production_matches"), patch.object(release, "schema", return_value="schema1"),
                  patch.object(release, "check_backup_runtime"), patch.object(release, "require_worker_graceful_stop"),
                            patch.object(release, "docker"),
                  patch.object(release, "images"), patch.object(release, "app_override", return_value="new"),
                  patch.object(release, "compose", return_value=b'{}'), patch.object(release, "compare_compose"),
                  patch.object(release, "verify_reviewed_images", side_effect=RuntimeError("bad probe")),
                  patch("builtins.input", return_value=candidate_sha), patch("builtins.print")):
                    stack.enter_context(ctx)
                run = stack.enter_context(patch.object(release, "run"))
                switch = stack.enter_context(patch.object(release, "switch"))
                with self.assertRaisesRegex(RuntimeError, "bad probe"):
                    release.release(cfg, candidate_sha, root, (Path("/descriptor"), "1" * 64))
                run.assert_not_called()
                switch.assert_not_called()

    def test_failed_postflight_rolls_back_before_verified_metadata(self):
        candidate_sha, previous = "a" * 40, "b" * 40
        candidate = {"revision": candidate_sha, "schema": "schema1",
                     "images": {s: {"id": s} for s in release.SERVICES}}
        snapshot = "d" * 64
        backup = json.dumps({"snapshot": snapshot, "restored_snapshot": snapshot, "schema": "schema1",
                             "ledger_ok": True, "retention_ok": True}).encode()
        with TemporaryDirectory() as tmp:
            root = Path(tmp); lock_path = root / "deploy.lock"; lock_path.touch()
            override = root / "old.yaml"; override.write_text("old")
            live = root / "active-release.json"
            live.write_text("{}")
            baseline = {"active_sha256": release.sha(live),"revision": previous, "schema": "schema1", "override": str(override),
                        "images": candidate["images"]}
            live = root / "active-release.json"
            cfg = {"state": tmp, "lock": str(lock_path), "github": "repo", "github_token_file": "/token",
                   "env_file": "/private/env", "backup_restore": "/backup", "active_release": str(live),
                   "containers": {"backend": "backend", "worker": "worker"}}
            def read_value(path):
                return {"revision": previous} if Path(path) == live else baseline
            with ExitStack() as stack:
                for ctx in (patch.object(release, "trusted", side_effect=lambda p, *args: Path(p)),
                            patch.object(release, "read", side_effect=read_value),
                            patch.object(release, "assert_scope", return_value=True),
                            patch.object(release, "artifact", return_value=(candidate, Path("/archive"), 42)),
                            patch.object(release, "verify_archive"),
                            patch.object(release, "read_preflight_descriptor",
                                         return_value={"caddy_config_sha256": "2" * 64}),
                            patch.object(release, "single_operator_receipt_inputs"),
                            patch.object(release, "require_external_review"),
                            patch.object(release, "require_feature_plan", return_value={}),
                            patch.object(release, "require_postflight_tool"),
                            patch.object(release, "run_locked_preflight", return_value={}),
                            patch.object(release, "production_matches", return_value={}),
                            patch.object(release, "schema", return_value="schema1"),
                            patch.object(release, "check_backup_runtime"), patch.object(release, "require_worker_graceful_stop"),
                            patch.object(release, "docker"),
                            patch.object(release, "images"), patch.object(release, "app_override", return_value="new"),
                            patch.object(release, "compose", return_value=b'{}'), patch.object(release, "compare_compose"),
                            patch.object(release, "verify_reviewed_images"), patch.object(release, "run", return_value=backup),
                            patch.object(release, "drain_worker"),
                            patch.object(release, "switch"), patch.object(release, "wait_smoke"),
                            patch.object(release, "smoke", return_value={}), patch.object(release.time, "sleep"),
                            patch.object(release.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b'', b'')),
                            patch.object(release, "run_reviewed_postflight", side_effect=RuntimeError("postflight failed")),
                            patch.object(release, "verify_ingress_configuration", return_value={}),
                            patch("builtins.input", return_value=f"{candidate_sha} {'1' * 64}"), patch("builtins.print")):
                    stack.enter_context(ctx)
                rollback = stack.enter_context(patch.object(release, "rollback_interrupted"))
                replace = stack.enter_context(patch.object(release.os, "replace"))
                with self.assertRaisesRegex(RuntimeError, "postflight failed"):
                    release.release(cfg, candidate_sha, root, (Path("/descriptor"), "1" * 64))
                rollback.assert_called_once()
                self.assertEqual(rollback.call_args.args[1]["baseline"], baseline)
                self.assertFalse(any(call.args[1] == live for call in replace.call_args_list))
    def test_recover_publishes_only_the_verified_hash(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            root.chmod(0o700)
            live = root / "live.json"
            live.write_text('{"revision": "new"}')
            lock = root / "lock"
            lock.touch()
            cfg = {"state": tmp, "lock": str(lock), "active_release": str(live)}
            verified = {"schema": "head", "images": {}, "active_sha256": release.sha(live)}
            journal = release.recovery_journal(cfg)
            release.save(journal, {"version": 1, "baseline": {"active_sha256": "old"},
                                   "verified": verified, "stable": {}})
            with (patch.object(release, "private_file", side_effect=Path),
                  patch.object(release, "schema", return_value="head"),
                  patch.object(release, "production_matches"),
                  patch.object(release, "smoke", side_effect=RuntimeError("bad health")),
                  self.assertRaisesRegex(RuntimeError, "bad health")):
                release.recover_release(cfg)
            self.assertTrue(journal.exists())
            self.assertFalse((root / "active.json").exists())
            with (patch.object(release, "private_file", side_effect=Path),
                  patch.object(release, "schema", return_value="head"),
                  patch.object(release, "production_matches"),
                  patch.object(release, "smoke")):
                self.assertEqual(release.recover_release(cfg), "published")
            self.assertEqual(release.read(root / "active.json"), verified)
            self.assertFalse(journal.exists())

    def test_legacy_worker_reports_the_initial_transition(self):
        cfg = {"containers": {"worker": "worker"}}
        with (patch.object(release, "docker", return_value=b"0\n") as docker,
              patch.object(release, "inspect", return_value=[{"Config": {"Cmd": ["arq"]}}]),
              self.assertRaisesRegex(RuntimeError, "one-time graceful-stop transition")):
            release.require_worker_graceful_stop(cfg)
        self.assertEqual(docker.call_args.args[:4], ("exec", "worker", "python", "-B"))

    def test_worker_bridge_requires_the_exact_start_command(self):
        cfg = {"containers": {"worker": "worker"}}
        config = {"Cmd": release.WORKER_BRIDGE_COMMAND, "Entrypoint": None}
        with (patch.object(release, "docker", return_value=b"0\n"),
              patch.object(release, "inspect", return_value=[{"Config": config}])):
            release.require_worker_graceful_stop(cfg)
            config["Entrypoint"] = ["/bin/sh", "-c"]
            with self.assertRaisesRegex(RuntimeError, "one-time graceful-stop transition"):
                release.require_worker_graceful_stop(cfg)

    def test_worker_lease_distinguishes_retained_and_running_cron(self):
        cfg = {"containers": {"redis": "redis"}}
        lease = b"arq:in-progress:cron:dispatch:123\n"
        with patch.object(release, "docker", side_effect=[lease, b"\n", lease, b"123\n"]):
            self.assertFalse(release.worker_in_progress(cfg))
            self.assertTrue(release.worker_in_progress(cfg))

    def test_worker_lease_probe_rejects_invalid_redis_responses(self):
        cfg = {"containers": {"redis": "redis"}}
        with (patch.object(release, "docker", return_value=b"ERR probe failed\n"),
              self.assertRaisesRegex(RuntimeError, "Invalid Redis lease response")):
            release.worker_in_progress(cfg)
        with (patch.object(release, "docker", side_effect=[b"arq:in-progress:cron:dispatch:123\n", b"WRONGTYPE\n"]),
              self.assertRaisesRegex(RuntimeError, "Invalid Redis queue response")):
            release.worker_in_progress(cfg)

    def test_worker_drain_rejects_cancelled_jobs(self):
        cfg = {"containers": {"worker": "worker", "redis": "redis"}}
        states = [[{"Id": "id", "State": {"Running": True}}],
                  [{"Id": "id", "State": {"Running": False, "ExitCode": 0}}]]
        with (patch.object(release, "inspect", side_effect=states),
              patch.object(release, "require_worker_graceful_stop"),
              patch.object(release, "worker_logs",
                           return_value=[b"wait complete 1 ongoing to cancel"]),
              patch.object(release, "compose") as compose,
              self.assertRaisesRegex(RuntimeError, "all active jobs completed")):
            release.drain_worker(cfg, "/override")
        compose.assert_called_once_with(cfg, "/override", "stop", "-t", "125", "worker", timeout=140)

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

    def test_worker_start_uses_current_container_start_window(self):
        started = "2026-12-11T22:01:32.168412945Z"
        row = {"Id": "pinned-id", "State": {"StartedAt": started}}
        process = subprocess.CompletedProcess([], 0, stdout=b"", stderr=b"Starting worker for jobs")
        with patch.object(release.subprocess, "run", return_value=process) as run:
            release.require_worker_start(row)
            self.assertEqual(run.call_args.args[0], [
                "/usr/bin/docker", "logs", "--since", started, "--until",
                "2026-12-11T22:04:32.168412+00:00", "pinned-id",
            ])
            process.stderr = b"ordinary activity"
            with self.assertRaisesRegex(RuntimeError, "Worker startup not confirmed"):
                release.require_worker_start(row)

    def test_backend_worker_gate_checks_images_health_and_worker_start(self):
        names = {"backend": "backend", "worker": "worker", "redis": "redis"}
        expected = {name: {"id": name + "-image"} for name in ("backend", "worker")}
        rows = [{"Name": "/" + name, "Id": name, "Image": name + "-image",
                 "State": {"Running": True, "StartedAt": "2026-12-11T22:01:32Z"},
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
