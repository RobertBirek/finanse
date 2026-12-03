"""Migration and application recovery for an already prepared Finanse release.

The operator runner owns approval, both locks, write fencing, the verified
backup, and atomic metadata publication. This module owns the order of the
schema change, restore runtime activation, application switch, and recovery.
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class MigrationOperations:
    read_schema: Callable[[], tuple[str, ...]]
    migrator_quiescent: Callable[[], bool]
    inhibit_restore: Callable[[], None]
    migrate: Callable[[str], None]
    prepare_restore_runtime: Callable[[str], None]
    start_and_verify: Callable[[str, str], None]
    fence_application: Callable[[], None]


@dataclass(frozen=True)
class MigrationRelease:
    previous_schema: str
    target_schema: str
    previous_revision: str
    candidate_revision: str
    compatibility_revision: str

    def __post_init__(self) -> None:
        if not self.previous_schema or not self.target_schema:
            raise ValueError("Both schema revisions are required")
        if self.previous_schema == self.target_schema:
            raise ValueError("A migration release must change the schema")
        revisions = (self.previous_revision, self.candidate_revision, self.compatibility_revision)
        if not all(revisions) or len(set(revisions)) != 3:
            raise ValueError("Use distinct previous, candidate and compatibility revisions")


class RecoveryRequired(RuntimeError):
    """Automatic recovery could not establish a safe state."""


class ApplicationRecovered(RuntimeError):
    """The release failed and a compatible application was verified."""

    def __init__(self, revision: str, schema: str):
        super().__init__(f"Recovered application {revision} on schema {schema}")
        self.revision = revision
        self.schema = schema


def _require_schema(ops: MigrationOperations, expected: str) -> None:
    if ops.read_schema() != (expected,):
        raise RecoveryRequired(f"Expected exactly one Alembic revision: {expected}")


def execute_migration(release: MigrationRelease, ops: MigrationOperations) -> None:
    """Run one migration attempt. Return only after verifying the new app.

    The caller must keep other writers fenced and hold both locks. The
    migrator witness must prove that no previously submitted migration can
    still start or run. Inhibition must be idempotent so recovery can reapply
    it after a candidate runtime has been activated. The runtime callback
    checks the approved runtime,
    updates the pointer if needed, and releases inhibition for that schema.
    The application callback may use only reviewed image pins and Compose.
    The fence callback stops any application writers started during rollout
    and verifies that they have drained before recovery reads the schema.
    """
    if not ops.migrator_quiescent():
        raise RecoveryRequired("A previous migrator is still running or uncertain")
    _require_schema(ops, release.previous_schema)
    ops.inhibit_restore()

    try:
        ops.migrate(release.target_schema)
        if not ops.migrator_quiescent():
            raise RecoveryRequired("Migration has no confirmed terminal outcome")
        _require_schema(ops, release.target_schema)
        ops.prepare_restore_runtime(release.target_schema)
        ops.start_and_verify(release.candidate_revision, release.target_schema)
        _require_schema(ops, release.target_schema)
    except BaseException as failure:
        try:
            if not ops.migrator_quiescent():
                raise RecoveryRequired("Migration is still running or its outcome is uncertain")
            ops.inhibit_restore()
            ops.fence_application()
            observed = ops.read_schema()
            if observed == (release.previous_schema,):
                revision, schema = release.previous_revision, release.previous_schema
            elif observed == (release.target_schema,):
                revision, schema = release.compatibility_revision, release.target_schema
            else:
                raise RecoveryRequired("No approved app for the observed Alembic state")

            ops.prepare_restore_runtime(schema)
            _require_schema(ops, schema)
            ops.start_and_verify(revision, schema)
            _require_schema(ops, schema)
        except RecoveryRequired:
            raise
        except BaseException as recovery_failure:
            raise RecoveryRequired("Could not verify application recovery") from recovery_failure
        raise ApplicationRecovered(revision, schema) from failure
