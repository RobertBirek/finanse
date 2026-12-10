"""Bind the migration phase to the existing release controller's Compose operations.

The release operator supplies approved inputs after fencing and verifying a
backup, and holds the deploy and backup locks for this phase. The returned
outcome is consumed before publishing production metadata.
"""

import fcntl
import json
import os
import re
import stat
import subprocess
import tempfile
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


class BackupOutcomeUnknown(RuntimeError):
    """A started backup did not produce trustworthy evidence; retain the fence."""


def hold_approved_lock(fd: int, path: Path) -> None:
    """Hold an already opened lock file; caller owns its descriptor and lifetime."""
    if type(fd) is not int or not 3 <= fd <= 999 or not path.is_absolute():
        raise ValueError("Invalid lock input")
    opened, expected = os.fstat(fd), path.lstat()
    if (
        not stat.S_ISREG(opened.st_mode)
        or not stat.S_ISREG(expected.st_mode)
        or opened.st_uid != os.geteuid()
        or opened.st_mode & 0o022
        or (opened.st_dev, opened.st_ino) != (expected.st_dev, expected.st_ino)
    ):
        raise ValueError("Lock descriptor does not match the approved file")
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def run_verified_backup(
    executable: Path,
    revision: str,
    schema: str,
    evidence: Path,
    *,
    lock_fd: int,
    lock_path: Path,
    timeout: int = 720,
) -> dict:
    """Run an already trusted, approved backup while retaining its operation lock.

    The caller owns both release locks, approves the inputs and fences writers.
    This validates the helper's result; it is not an approval or a standalone
    migration runner. The caller must keep lock_fd open through the migration.
    Failure or invalid evidence after start is uncertain: descendants may still
    be running, so the caller must retain the lock and fence until investigated.
    A surviving process in the backup process group also makes the outcome
    uncertain. A process that leaves this group requires separate containment.
    """
    if (
        not executable.is_absolute()
        or not evidence.is_absolute()
        or not lock_path.is_absolute()
        or not re.fullmatch(r"[a-f0-9]{40}", revision)
        or not re.fullmatch(r"[A-Za-z0-9_]{1,32}", schema)
        or type(lock_fd) is not int
        or not 3 <= lock_fd <= 999
        or timeout <= 0
    ):
        raise ValueError("Invalid backup inputs")
    info = evidence.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise ValueError("Backup evidence directory must be private and owned")
    hold_approved_lock(lock_fd, lock_path)
    # Descendants may inherit stdout/stderr. Pipes could keep communicate()
    # waiting after a timeout even when the direct child has been killed.
    with (
        tempfile.TemporaryFile(dir=evidence) as stdout,
        tempfile.TemporaryFile(dir=evidence) as stderr,
    ):
        try:
            process = subprocess.Popen(
                [str(executable), revision, schema, str(evidence), str(lock_fd)],
                pass_fds=(lock_fd,),
                env={
                    "PATH": "/usr/bin:/bin",
                    "HOME": "/root",
                    "GH_PROMPT_DISABLED": "1",
                },
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
            try:
                returncode = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
        except subprocess.TimeoutExpired:
            raise BackupOutcomeUnknown(
                "Backup timed out; retain lock and investigate"
            ) from None
        if returncode != 0:
            raise BackupOutcomeUnknown("Backup failed; retain lock and investigate")
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            pass
        except OSError as error:
            raise BackupOutcomeUnknown(
                "Cannot establish backup process group state; retain lock and investigate"
            ) from error
        else:
            raise BackupOutcomeUnknown(
                "Backup process group is still alive; retain lock and investigate"
            )
        stdout.seek(0)
        raw_result = stdout.read(16385)
    if len(raw_result) > 16384:
        raise BackupOutcomeUnknown(
            "Invalid backup evidence; retain lock and investigate"
        )
    try:
        backup = json.loads(raw_result)
    except (ValueError, UnicodeError) as error:
        raise BackupOutcomeUnknown(
            "Invalid backup evidence; retain lock and investigate"
        ) from error
    if (
        not isinstance(backup, dict)
        or set(backup)
        != {"snapshot", "restored_snapshot", "schema", "ledger_ok", "retention_ok"}
        or not isinstance(backup["snapshot"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", backup["snapshot"])
        or backup["snapshot"] != backup["restored_snapshot"]
        or backup["schema"] != schema
        or backup["ledger_ok"] is not True
        or backup["retention_ok"] is not True
    ):
        raise BackupOutcomeUnknown(
            "Backup or isolated restore evidence is invalid; retain lock and investigate"
        )
    return backup


def create_private_migrator_log(path: Path) -> int:
    """Create evidence once in an owned private directory, without following a final symlink."""
    if not path.is_absolute() or path.name in ("", ".", ".."):
        raise ValueError("An absolute private evidence path is required")
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
        ):
            raise ValueError(
                "Evidence directory must be private and owned by the operator"
            )
        return os.open(
            path.name,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
    finally:
        os.close(directory)


def retained_migrators_quiescent(
    controller: Controller,
    project: str,
    approved: Mapping[str, tuple[str, str]],
    *,
    current: str | None = None,
) -> bool:
    """Check every backend one-off against approved exited-container witnesses.

    This is a read-only observation, not a lock or an approval. A current
    migration is excluded here and must be checked separately by the caller.
    """
    if (
        not isinstance(project, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project)
        or not isinstance(approved, Mapping)
        or len(approved) > 3
    ):
        return False
    if current is not None and (
        not isinstance(current, str) or not re.fullmatch(r"[a-f0-9]{64}", current)
    ):
        return False
    if current in approved:
        return False
    if any(
        not isinstance(key, str)
        or not re.fullmatch(r"[a-f0-9]{64}", key)
        or not isinstance(value, tuple)
        or len(value) != 2
        or not isinstance(value[0], str)
        or not re.fullmatch(r"sha256:[a-f0-9]{64}", value[0])
        or not isinstance(value[1], str)
        or not value[1]
        for key, value in approved.items()
    ):
        return False
    try:
        output = controller.docker(
            "ps",
            "-aq",
            "--no-trunc",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            "label=com.docker.compose.service=backend",
            "--filter",
            "label=com.docker.compose.oneoff=True",
        )
        identifiers = output.decode("ascii").splitlines()
        expected = set(approved) | ({current} if current else set())
        if len(identifiers) != len(expected) or set(identifiers) != expected:
            return False
        if not approved:
            return True
        witness_format = (
            "[{{json .Id}},{{json .Image}},{{json .State.Status}},{{json .State.Running}},"
            "{{json .State.Restarting}},{{json .State.ExitCode}},{{json .State.FinishedAt}},"
            "{{json .HostConfig.RestartPolicy.Name}},"
            '{{json (index .Config.Labels "com.docker.compose.project")}},'
            '{{json (index .Config.Labels "com.docker.compose.service")}},'
            '{{json (index .Config.Labels "com.docker.compose.oneoff")}}]'
        )
        for identifier, (image, finished) in approved.items():
            value = json.loads(
                controller.docker("inspect", "--format", witness_format, identifier)
            )
            if (
                not isinstance(value, list)
                or len(value) != 11
                or value[:3] != [identifier, image, "exited"]
                or value[3] is not False
                or value[4] is not False
                or type(value[5]) is not int
                or value[5] != 0
                or value[6:10] != [finished, "no", project, "backend"]
                or not isinstance(value[10], str)
                or value[10].lower() != "true"
            ):
                return False
        return True
    except (
        OSError,
        subprocess.SubprocessError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        UnicodeError,
    ):
        return False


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
    retained_migrators: Mapping[str, tuple[str, str]],
    inhibit_restore: Callable[[], None],
    prepare_restore_runtime: Callable[[str], None],
    fence_application: Callable[[], None],
    timeout: int = 300,
) -> None:
    """Apply the approved revision and start its application or raise a recovery outcome."""
    required = {
        release.previous_revision,
        release.candidate_revision,
        release.compatibility_revision,
    }
    if set(applications) != required:
        raise ValueError("Expected precisely the three approved application manifests")
    if timeout <= 0:
        raise ValueError("Migration timeout must be positive")
    for app in applications.values():
        if set(app.images) != {"backend", "worker", "frontend"}:
            raise ValueError("Each application needs three approved image pins")
        controller.images(app.images)

    candidate = applications[release.candidate_revision]
    candidate_image = candidate.images["backend"].get("id", "")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", candidate_image):
        raise ValueError("The migrator requires a full immutable backend image ID")
    submitted = False
    migrator_id: str | None = None

    def migrate(target: str) -> None:
        nonlocal migrator_id, submitted
        fd = create_private_migrator_log(migrator_log)
        with os.fdopen(fd, "wb") as log:
            submitted = True
            # Compose otherwise resolves a mutable tag after the earlier image
            # check, leaving a window in which a different migrator could run.
            with tempfile.TemporaryDirectory(
                prefix="finanse-migrator-pin-"
            ) as directory:
                pin = Path(directory) / "image.json"
                pin.write_text(
                    json.dumps({"services": {"backend": {"image": candidate_image}}})
                )
                output = controller.compose(
                    config,
                    (candidate.override, pin),
                    "run",
                    "--detach",
                    "--no-deps",
                    "--pull",
                    "never",
                    "-T",
                    "backend",
                    "alembic",
                    "upgrade",
                    target,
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
        if submitted and migrator_id is None:
            return False
        if not retained_migrators_quiescent(
            controller,
            config.get("project", ""),
            retained_migrators,
            current=migrator_id,
        ):
            return False
        if not submitted:
            return True
        status = controller.docker(
            "inspect",
            "--format",
            "{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}",
            migrator_id,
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


def run_prepared_migration(
    release: MigrationRelease,
    controller: Controller,
    config: dict,
    applications: Mapping[str, Application],
    stable: dict,
    *,
    deploy_lock_fd: int,
    deploy_lock_path: Path,
    backup_lock_fd: int,
    backup_lock_path: Path,
    backup_executable: Path,
    evidence_directory: Path,
    retained_migrators: Mapping[str, tuple[str, str]],
    verify_approval: Callable[[], None],
    verify_initial_preflight: Callable[[], None],
    verify_locked_preflight: Callable[[], None],
    fence_and_drain: Callable[[], None],
    verify_backup_quiescent: Callable[[], bool],
    verify_fence_and_backup_binding: Callable[[dict], None],
    inhibit_restore: Callable[[], None],
    prepare_restore_runtime: Callable[[str, dict], None],
    fence_application: Callable[[], None],
) -> dict:
    """Sequence externally approved gates; this is not a production entry point.

    The operator must supply trusted executable and evidence pins, independently
    verified approval and concrete fence/preflight implementations. Descriptors
    stay owned by the caller on every outcome; an uncertain backup or migrator
    must keep its locks and fence until investigated. Publishing release metadata
    and opening the fence are deliberately outside this uninstalled prototype.
    The caller must implement backup quiescence for all descendants and
    daemon-side work, including uncertain requests. The process-group probe
    alone is insufficient. Failure keeps the caller's locks and fence in place.
    The post-backup gate must verify the fence and backup binding; it is not a
    replay of the V2 preflight against an inventory of services now stopped.
    """
    if not re.fullmatch(r"[a-f0-9]{40}", release.candidate_revision):
        raise ValueError("An exact candidate revision is required")
    verify_approval()
    verify_initial_preflight()
    hold_approved_lock(deploy_lock_fd, deploy_lock_path)
    hold_approved_lock(backup_lock_fd, backup_lock_path)
    if os.fstat(deploy_lock_fd).st_ino == os.fstat(backup_lock_fd).st_ino and (
        os.fstat(deploy_lock_fd).st_dev == os.fstat(backup_lock_fd).st_dev
    ):
        raise ValueError("Deploy and backup locks must be distinct")
    verify_locked_preflight()
    fence_and_drain()
    backup = run_verified_backup(
        backup_executable,
        release.candidate_revision,
        release.previous_schema,
        evidence_directory,
        lock_fd=backup_lock_fd,
        lock_path=backup_lock_path,
    )
    try:
        quiescent = verify_backup_quiescent()
    except Exception as error:
        raise BackupOutcomeUnknown("Cannot verify backup quiescence") from error
    if quiescent is not True:
        raise BackupOutcomeUnknown("Backup quiescence is not confirmed")
    verify_fence_and_backup_binding(backup)
    run_migration_phase(
        release,
        controller,
        config,
        applications,
        stable,
        migrator_log=evidence_directory / "migration.log",
        retained_migrators=retained_migrators,
        inhibit_restore=inhibit_restore,
        prepare_restore_runtime=lambda schema: prepare_restore_runtime(schema, backup),
        fence_application=fence_application,
    )
    return backup
