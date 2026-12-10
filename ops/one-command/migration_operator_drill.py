import fcntl
import json
import os
import runpy
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from migration_operator import Application, run_prepared_migration
from migration_release import ApplicationRecovered, MigrationRelease, RecoveryRequired


def docker(*args, timeout=45):
    return subprocess.check_output(
        ("docker", *args), stderr=subprocess.PIPE, timeout=timeout
    )


def drill(interrupt):
    project = "finanse-migration-drill-" + uuid4().hex[:12]
    mutable_tag = f"local/{project}:synthetic"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ident = (
            docker("image", "inspect", "--format", "{{.Id}}", "postgres:16-alpine")
            .decode()
            .strip()
        )

        def sql(stmt):
            return (
                docker(
                    "exec",
                    project + "-postgres-1",
                    "psql",
                    "-U",
                    "synthetic",
                    "-d",
                    "synthetic",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-Atc",
                    stmt,
                )
                .decode()
                .strip()
            )

        migration = (
            'if [ "$1" = alembic ]; then '
            + ("sleep 30; " if interrupt else "")
            + "PGPASSWORD=synthetic psql -h postgres -U synthetic -d synthetic -v ON_ERROR_STOP=1 "
            "-c \"UPDATE alembic_version SET version_num='new_head'\"; "
            "else exec sleep 120; fi"
        )
        base = root / "compose.json"
        base.write_text(
            json.dumps(
                {
                    "services": {
                        "postgres": {
                            "image": "postgres:16-alpine",
                            "tmpfs": ["/var/lib/postgresql/data"],
                            "environment": {
                                "POSTGRES_USER": "synthetic",
                                "POSTGRES_PASSWORD": "synthetic",
                                "POSTGRES_DB": "synthetic",
                            },
                            "healthcheck": {
                                "test": [
                                    "CMD",
                                    "pg_isready",
                                    "-U",
                                    "synthetic",
                                    "-d",
                                    "synthetic",
                                ],
                                "interval": "1s",
                                "retries": 30,
                            },
                        },
                        "backend": {
                            "image": mutable_tag,
                            "entrypoint": ["sh", "-ec", migration, "drill"],
                            "command": ["app"],
                        },
                    }
                }
            )
        )
        apps = {}
        revisions = {"old": "1" * 40, "new": "2" * 40, "compat": "3" * 40}
        for rev in ("old", "new", "compat"):
            override = root / f"{rev}.json"
            override.write_text(
                json.dumps(
                    {"services": {"backend": {"labels": {"test.revision": rev}}}}
                )
            )
            apps[revisions[rev]] = Application(
                override,
                {
                    service: {"tag": mutable_tag, "id": ident}
                    for service in ("backend", "worker", "frontend")
                },
            )

        def compose(_, override, *args, timeout=45):
            prefix = ["compose", "-p", project, "-f", str(base)]
            if override is not None:
                for item in override if isinstance(override, tuple) else (override,):
                    prefix.extend(("-f", str(item)))
            if args and args[0] == "run":
                # Swap only the drill's unique tag after the operator has
                # checked it, then restore it after Compose starts the job.
                docker("tag", "redis:7-alpine", mutable_tag)
                try:
                    changed = (
                        docker("image", "inspect", "--format", "{{.Id}}", mutable_tag)
                        .decode()
                        .strip()
                    )
                    assert changed != ident
                    return docker(*prefix, *args, timeout=timeout)
                finally:
                    docker("tag", "postgres:16-alpine", mutable_tag)
            return docker(*prefix, *args, timeout=timeout)

        def controlled_docker(*args, **kwargs):
            if interrupt and args[0] == "wait":
                raise InterruptedError(
                    "synthetic signal while Docker migrator is still running"
                )
            return docker(*args, **kwargs)

        def images(manifest):
            for image in manifest.values():
                assert (
                    docker("image", "inspect", "--format", "{{.Id}}", image["tag"])
                    .decode()
                    .strip()
                    == image["id"]
                )

        def smoke(_, _pins, __):
            revision = (
                docker(
                    "inspect",
                    "--format",
                    '{{index .Config.Labels "test.revision"}}',
                    project + "-backend-1",
                )
                .decode()
                .strip()
            )
            assert (
                docker(
                    "inspect", "--format", "{{.State.Running}}", project + "-backend-1"
                ).strip()
                == b"true"
            )
            if revision == "new":
                raise RuntimeError("synthetic candidate health failure")
            assert revision == "compat"

        def runtime(schema, backup):
            assert backup == evidence
            assert sql("SELECT version_num FROM alembic_version") == schema
            marker.unlink(missing_ok=True)

        pointer = runpy.run_path(
            str(Path(__file__).resolve().parents[1] / "restore_runtime_pointer.py")
        )
        inhibitor = pointer["OwnedRestoreInhibition"](root, owner_uid=os.geteuid())
        marker = root / "restore-runtime-inhibited"
        operation_lock = root / "operation.lock"
        operation_lock.touch(mode=0o600)
        operation_fd = os.open(operation_lock, os.O_RDWR)
        fcntl.flock(operation_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy_lock = root / "deploy.lock"
        deploy_lock.touch(mode=0o600)
        deploy_fd = os.open(deploy_lock, os.O_RDWR)
        fake_backup = root / "synthetic-backup"
        evidence = {
            "snapshot": "a" * 64,
            "restored_snapshot": "a" * 64,
            "schema": "old_head",
            "ledger_ok": True,
            "retention_ok": True,
        }
        fake_backup.write_text(
            "#!/usr/bin/python3\nimport fcntl,sys\n"
            "fcntl.flock(int(sys.argv[4]), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            f"assert sys.argv[1] == {revisions['new']!r} and sys.argv[2] == 'old_head'\n"
            f"print({json.dumps(json.dumps(evidence))})\n"
        )
        fake_backup.chmod(0o700)
        controller = SimpleNamespace(
            compose=compose,
            docker=controlled_docker,
            schema=lambda _: sql("SELECT version_num FROM alembic_version"),
            images=images,
            switch=lambda cfg, ov, _pins: compose(
                cfg, ov, "up", "-d", "--no-deps", "--no-build", "backend"
            ),
            wait_smoke=smoke,
        )

        def verify_synthetic_fenced_backup(backup):
            assert backup == evidence
            assert sql("SELECT version_num FROM alembic_version") == "old_head"
            assert not docker(
                "ps",
                "-q",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--filter",
                "label=com.docker.compose.service=backend",
                "--filter",
                "label=com.docker.compose.oneoff=False",
            ).strip()

        try:
            docker("tag", "postgres:16-alpine", mutable_tag)
            compose({}, None, "up", "-d", "--wait", "postgres")
            sql(
                "CREATE TABLE alembic_version(version_num text); INSERT INTO alembic_version VALUES ('old_head')"
            )
            try:
                run_prepared_migration(
                    MigrationRelease(
                        "old_head",
                        "new_head",
                        revisions["old"],
                        revisions["new"],
                        revisions["compat"],
                    ),
                    controller,
                    {"project": project},
                    apps,
                    {},
                    deploy_lock_fd=deploy_fd,
                    deploy_lock_path=deploy_lock,
                    backup_lock_fd=operation_fd,
                    backup_lock_path=operation_lock,
                    backup_executable=fake_backup,
                    evidence_directory=root,
                    retained_migrators={},
                    verify_approval=lambda: None,
                    verify_initial_preflight=lambda: None,
                    verify_locked_preflight=lambda: None,
                    fence_and_drain=lambda: None,
                    verify_backup_quiescent=lambda: True,
                    verify_fence_and_backup_binding=verify_synthetic_fenced_backup,
                    inhibit_restore=inhibitor.ensure,
                    prepare_restore_runtime=runtime,
                    fence_application=lambda: compose(
                        {}, apps[revisions["new"]].override, "stop", "backend"
                    ),
                )
            except RecoveryRequired:
                assert interrupt and marker.exists()
                assert sql("SELECT version_num FROM alembic_version") == "old_head"
                assert not docker(
                    "ps",
                    "-q",
                    "--filter",
                    f"label=com.docker.compose.project={project}",
                    "--filter",
                    "label=com.docker.compose.service=backend",
                    "--filter",
                    "label=com.docker.compose.oneoff=False",
                ).strip()
                cid = (root / "migration.log").read_text().splitlines()[0].split()[-1]
                assert (
                    docker("inspect", "--format", "{{.State.Status}}", cid).strip()
                    == b"running"
                )
                print(
                    "PASS: interrupted wait, real migrator still running, restore inhibited",
                    flush=True,
                )
            except ApplicationRecovered as result:
                assert (
                    not interrupt
                    and result.revision == revisions["compat"]
                    and not marker.exists()
                )
                assert sql("SELECT version_num FROM alembic_version") == "new_head"
                print(
                    "PASS: candidate health failure after migration, compatibility application started",
                    flush=True,
                )
            else:
                raise AssertionError("Fault injection did not trigger")
        finally:
            try:
                compose({}, None, "down", "--volumes", "--remove-orphans")
            finally:
                try:
                    docker("image", "rm", mutable_tag)
                finally:
                    inhibitor.close()
                    os.close(operation_fd)
                    os.close(deploy_fd)


for interrupt in (True, False):
    drill(interrupt)
