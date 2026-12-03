"""Bind the migration phase to the existing release controller's Compose operations.

The release operator supplies approved inputs after fencing and verifying a
backup, and holds the deploy and backup locks for this phase. The returned
outcome is consumed before publishing production metadata.
"""

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from migration_release import MigrationOperations, MigrationRelease, execute_migration


class Controller(Protocol):
    def compose(self, config, override, *args, timeout: int = 60) -> bytes: ...
    def docker(self, *args, timeout: int = 60) -> bytes: ...
    def schema(self, config) -> str: ...
    def images(self, manifest) -> None: ...
    def switch(self, config, override, images) -> None: ...
    def wait_smoke(self, config, images, stable) -> None: ...


@dataclass(frozen=True)
class Application:
    override: Path
    images: dict[str, dict[str, str]]


def run_migration_phase(
    release: MigrationRelease,
    controller: Controller,
    config: dict,
    applications: Mapping[str, Application],
    stable: dict,
    *,
    migrator_log: Path,
    no_prior_migrator: Callable[[], bool],
    inhibit_restore: Callable[[], None],
    prepare_restore_runtime: Callable[[str], None],
    fence_application: Callable[[], None],
    timeout: int = 300,
) -> None:
    """Apply the approved revision and start its application or raise a recovery outcome."""
    required = {release.previous_revision, release.candidate_revision, release.compatibility_revision}
    if set(applications) != required:
        raise ValueError("Expected precisely the three approved application manifests")
    if timeout <= 0:
        raise ValueError("Migration timeout must be positive")
    for app in applications.values():
        if set(app.images) != {"backend", "worker", "frontend"}:
            raise ValueError("Each application needs three approved image pins")
        controller.images(app.images)

    candidate = applications[release.candidate_revision]
    submitted = False
    migrator_id: str | None = None

    def migrate(target: str) -> None:
        nonlocal migrator_id, submitted
        fd = os.open(migrator_log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as log:
            submitted = True
            output = controller.compose(
                config, candidate.override, "run", "--detach", "--no-deps", "--pull", "never", "-T",
                "backend", "alembic", "upgrade", target,
            )
            reported = output.decode("ascii").strip()
            if not re.fullmatch(r"[a-f0-9]{64}", reported):
                raise RuntimeError("Compose did not return the full migrator ID")
            image_id = controller.docker("inspect", "--format", "{{.Image}}", reported)
            if image_id.decode("ascii").strip() != candidate.images["backend"]["id"]:
                raise RuntimeError("Migrator image differs from the approved backend")
            migrator_id = reported
            log.write(b"Migrator container: " + output.strip() + b"\n")
            log.flush()
            os.fsync(log.fileno())
            result = controller.docker("wait", migrator_id, timeout=timeout)
            log.write(controller.docker("logs", migrator_id))
            if result.strip() != b"0":
                raise RuntimeError("Alembic migration failed")

    def quiescent() -> bool:
        if not submitted:
            return no_prior_migrator()
        if migrator_id is None:
            return False
        status = controller.docker(
            "inspect", "--format", "{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}", migrator_id
        )
        return status.strip() == b"exited no"

    def start_and_verify(revision: str, _schema: str) -> None:
        app = applications[revision]
        controller.images(app.images)
        controller.switch(config, app.override, app.images)
        controller.wait_smoke(config, app.images, stable)

    execute_migration(
        release,
        MigrationOperations(
            read_schema=lambda: tuple(controller.schema(config).splitlines()),
            migrator_quiescent=quiescent,
            inhibit_restore=inhibit_restore,
            migrate=migrate,
            prepare_restore_runtime=prepare_restore_runtime,
            start_and_verify=start_and_verify,
            fence_application=fence_application,
        ),
    )
