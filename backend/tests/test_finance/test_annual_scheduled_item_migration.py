import importlib.util
import uuid
from datetime import date
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from tests import migration_fixtures

owned_migration_database = migration_fixtures.owned_migration_database


def revision():
    path = (
        Path(__file__).resolve().parents[2]
        / "migrations/versions/b1c2d3e4f5a6_annual_scheduled_finance_items.py"
    )
    spec = importlib.util.spec_from_file_location("annual_scheduled_item_revision", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_annual_constraint_explicitly_rejects_null_month(monkeypatch) -> None:
    migration = revision()
    constraints = {}

    class Recorder:
        def add_column(self, *args, **kwargs):
            pass

        def drop_constraint(self, *args, **kwargs):
            pass

        def create_check_constraint(self, name, table, condition):
            constraints[name] = condition

    monkeypatch.setattr(migration, "op", Recorder())
    migration.upgrade()
    assert "due_month IS NOT NULL" in constraints["ck_scheduled_finance_item_due_month"]


def test_populated_annual_schedule_downgrade_refuses_before_schema_changes(monkeypatch) -> None:
    migration = revision()
    queries: list[str] = []
    ddl: list[str] = []

    class Connection:
        def execute(self, query):
            queries.append(str(query))

        def scalar(self, query):
            queries.append(str(query))
            return True

    class Recorder:
        def get_bind(self):
            return Connection()

        def __getattr__(self, name):
            return lambda *args, **kwargs: ddl.append(name)

    monkeypatch.setattr(migration, "op", Recorder())

    with pytest.raises(RuntimeError, match="annual scheduled"):
        migration.downgrade()

    assert "ACCESS EXCLUSIVE" in queries[0]
    assert "cadence = 'annual'" in queries[1]
    assert ddl == []


def test_populated_conditional_obligation_downgrade_refuses_before_schema_changes(
    monkeypatch,
) -> None:
    path = (
        Path(__file__).resolve().parents[2]
        / "migrations/versions/c3d4e5f6a7b8_conditional_recurring_obligations.py"
    )
    spec = importlib.util.spec_from_file_location("conditional_obligation_revision", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    queries: list[str] = []
    ddl: list[str] = []

    class Connection:
        def execute(self, query):
            queries.append(str(query))

        def scalar(self, query):
            queries.append(str(query))
            return True

    class Recorder:
        def get_bind(self):
            return Connection()

        def __getattr__(self, name):
            return lambda *args, **kwargs: ddl.append(name)

    monkeypatch.setattr(migration, "op", Recorder())

    with pytest.raises(RuntimeError, match="conditional recurring obligations"):
        migration.downgrade()

    assert "ACCESS EXCLUSIVE" in queries[0]
    assert "conditional_recurring_obligations" in queries[1]
    assert ddl == []


def test_conditional_obligation_timestamp_migration_precedes_import_evidence_head(
    monkeypatch,
) -> None:
    """Fails if the obligation table misses inherited Base timestamp columns."""
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "migrations"))
    scripts = ScriptDirectory.from_config(config)

    assert len(scripts.get_heads()) == 1
    assert "e6f7a8b9c0d1" in {revision.revision for revision in scripts.walk_revisions()}
    path = backend / "migrations/versions/d4e5f6a7b8c9_conditional_obligation_timestamps.py"
    spec = importlib.util.spec_from_file_location("conditional_obligation_timestamps", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "c3d4e5f6a7b8"

    columns = []

    class Recorder:
        def add_column(self, table, column):
            assert table == "conditional_recurring_obligations"
            columns.append(column)

    monkeypatch.setattr(migration, "op", Recorder())
    migration.upgrade()

    assert [
        (column.name, column.nullable, str(column.server_default.arg)) for column in columns
    ] == [
        ("created_at", False, "now()"),
        ("updated_at", False, "now()"),
    ]


def test_import_evidence_link_migration_is_the_only_alembic_head(monkeypatch) -> None:
    """The import link is additive and its DB uniqueness, not a read heuristic, is authoritative."""
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "migrations"))
    scripts = ScriptDirectory.from_config(config)

    assert len(scripts.get_heads()) == 1
    assert "e6f7a8b9c0d1" in {revision.revision for revision in scripts.walk_revisions()}
    path = backend / "migrations/versions/e6f7a8b9c0d1_conditional_obligation_import_evidence.py"
    spec = importlib.util.spec_from_file_location("conditional_obligation_import_evidence", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "d4e5f6a7b8c9"

    calls: list[tuple[str, tuple[object, ...]]] = []

    class Recorder:
        def __getattr__(self, name):
            return lambda *args, **kwargs: calls.append((name, args))

    monkeypatch.setattr(migration, "op", Recorder())
    migration.upgrade()

    assert (
        "create_unique_constraint",
        ("uq_bank_import_evidence_owner", "bank_import_evidence", ["id", "user_id"]),
    ) in calls
    assert any(
        name == "add_column"
        and args[0] == "conditional_recurring_obligations"
        and args[1].name == "import_evidence_id"
        and args[1].nullable
        for name, args in calls
    )
    assert (
        "create_unique_constraint",
        (
            "uq_conditional_obligation_owner_import_evidence",
            "conditional_recurring_obligations",
            ["user_id", "import_evidence_id"],
        ),
    ) in calls


def test_import_evidence_link_downgrade_refuses_before_ddl(monkeypatch) -> None:
    backend = Path(__file__).resolve().parents[2]
    path = backend / "migrations/versions/e6f7a8b9c0d1_conditional_obligation_import_evidence.py"
    spec = importlib.util.spec_from_file_location("conditional_obligation_import_evidence", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    queries: list[str] = []
    ddl: list[str] = []

    class Connection:
        def execute(self, query):
            queries.append(str(query))

        def scalar(self, query):
            queries.append(str(query))
            return True

    class Recorder:
        def get_bind(self):
            return Connection()

        def __getattr__(self, name):
            return lambda *args, **kwargs: ddl.append(name)

    monkeypatch.setattr(migration, "op", Recorder())

    with pytest.raises(RuntimeError, match="import-linked"):
        migration.downgrade()

    assert "ACCESS EXCLUSIVE" in queries[0]
    assert "import_evidence_id IS NOT NULL" in queries[1]
    assert ddl == []


def test_populated_timestamp_migration_downgrade_refuses_before_schema_changes(monkeypatch) -> None:
    backend = Path(__file__).resolve().parents[2]
    path = backend / "migrations/versions/d4e5f6a7b8c9_conditional_obligation_timestamps.py"
    spec = importlib.util.spec_from_file_location("conditional_obligation_timestamps", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    queries: list[str] = []
    ddl: list[str] = []

    class Connection:
        def execute(self, query):
            queries.append(str(query))

        def scalar(self, query):
            queries.append(str(query))
            return True

    class Recorder:
        def get_bind(self):
            return Connection()

        def __getattr__(self, name):
            return lambda *args, **kwargs: ddl.append(name)

    monkeypatch.setattr(migration, "op", Recorder())

    with pytest.raises(RuntimeError, match="conditional recurring obligations"):
        migration.downgrade()

    assert "ACCESS EXCLUSIVE" in queries[0]
    assert "conditional_recurring_obligations" in queries[1]
    assert ddl == []


@pytest.mark.migration
async def test_timestamp_migration_preserves_obligation_for_orm_and_forecast(
    owned_migration_database: migration_fixtures.MigrationDatabase,
) -> None:
    """Real Alembic, rather than create_all, preserves a c3 declaration at d4."""
    from app.finance.models import ConditionalRecurringObligation
    from app.finance.service import get_cashflow_forecast

    database = owned_migration_database
    await database.migrate("upgrade", "c3d4e5f6a7b8")
    owner, primary, fallback, obligation_id = [uuid.uuid4() for _ in range(4)]
    db = database.connection
    await db.execute(
        "INSERT INTO users(id,email,password_hash,display_name,is_active) VALUES($1,$2,$3,$4,true)",
        owner,
        f"{owner}@example.test",
        "test-only",
        "Migration test",
    )
    for account, name, currency in [(primary, "Primary", "EUR"), (fallback, "Fallback", "USD")]:
        await db.execute(
            "INSERT INTO accounts(id,user_id,name,type,currency,source,is_active,is_budget_account) "
            "VALUES($1,$2,$3,'checking',$4,'manual',true,true)",
            account,
            owner,
            name,
            currency,
        )
    await db.execute(
        "INSERT INTO conditional_recurring_obligations("
        "id,user_id,name,condition_key,condition_state,cadence,due_month,due_day,"
        "primary_account_id,primary_amount_minor,primary_currency,fallback_account_id,"
        "fallback_amount_minor,fallback_currency,is_active"
        ") VALUES($1,$2,'Migration obligation','migration','unknown','monthly',NULL,21,"
        "$3,10000,'EUR',$4,NULL,'USD',true)",
        obligation_id,
        owner,
        primary,
        fallback,
    )

    await database.migrate("upgrade", "d4e5f6a7b8c9")
    migrated = await db.fetchrow(
        "SELECT id, created_at, updated_at FROM conditional_recurring_obligations WHERE id=$1",
        obligation_id,
    )
    assert migrated is not None
    assert migrated["created_at"] is not None
    assert migrated["updated_at"] is not None

    # The current ORM includes import_evidence_id; exercise it only on head.
    await database.migrate("upgrade", "head")
    await database.verify_child()
    engine = create_async_engine(database.url)
    try:
        sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with sessions() as session:
            obligation = await session.scalar(
                select(ConditionalRecurringObligation).where(
                    ConditionalRecurringObligation.id == obligation_id
                )
            )
            assert obligation is not None
            assert obligation.created_at is not None
            assert obligation.updated_at is not None
            assert obligation.import_evidence_id is None
            forecast = await get_cashflow_forecast(session, owner, today=date(2026, 11, 20))
            assert "conditional_obligation_unresolved" in forecast.excluded_obligation_reasons
    finally:
        await engine.dispose()

    await database.migrate("downgrade", "d4e5f6a7b8c9")
    with pytest.raises(RuntimeError, match="conditional recurring obligations"):
        await database.migrate("downgrade", "c3d4e5f6a7b8")
    assert {
        row["column_name"]
        for row in await db.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND table_name = 'conditional_recurring_obligations' "
            "AND column_name IN ('created_at', 'updated_at')"
        )
    } == {"created_at", "updated_at"}
    assert await db.fetchval("SELECT version_num FROM alembic_version") == "d4e5f6a7b8c9"
    assert (
        await db.fetchval(
            "SELECT count(*) FROM conditional_recurring_obligations WHERE id=$1", obligation_id
        )
        == 1
    )
