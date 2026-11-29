"""Regression coverage for the old application on the newer recurring schema."""

import importlib.util
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.finance.schemas import ScheduledFinanceItemCreate, ScheduledFinanceItemUpdate
from tests import migration_fixtures
from tests.database_safety import verify_sqlalchemy

owned_migration_database = migration_fixtures.owned_migration_database


def _migration(revision: str):
    path = Path(__file__).resolve().parents[2] / f"migrations/versions/{revision}"
    spec = importlib.util.spec_from_file_location(revision[:8], path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _conditional_obligation_fixture(
    *,
    user_id: uuid.UUID | None = None,
    primary_account_id: uuid.UUID | None = None,
    fallback_account_id: uuid.UUID | None = None,
):
    """Synthetic post-migration row; the compatibility model is read-only."""
    from app.finance.models import ConditionalRecurringObligation

    return ConditionalRecurringObligation(
        id=uuid.uuid4(),
        user_id=user_id or uuid.uuid4(),
        name="Conditional EUR payment",
        condition_key="payday-condition",
        condition_state="unknown",
        cadence="monthly",
        due_month=None,
        due_day=21,
        primary_account_id=primary_account_id or uuid.uuid4(),
        primary_amount_minor=10_000,
        primary_currency="EUR",
        fallback_account_id=fallback_account_id or uuid.uuid4(),
        fallback_amount_minor=None,
        fallback_currency="USD",
        is_active=True,
    )


async def _create_synthetic_owner(db) -> uuid.UUID:
    """Persist the owner required by domain services and audit-event FKs."""
    from app.identity.models import User

    owner = uuid.uuid4()
    db.add(
        User(
            id=owner,
            email=f"{owner}@example.test",
            password_hash="test-only",
            display_name="Rollback compatibility test",
        )
    )
    await db.flush()
    return owner


@pytest.mark.asyncio
async def test_synthetic_owner_fixture_adds_and_flushes_a_real_user() -> None:
    class Session:
        def __init__(self) -> None:
            self.added: list[object] = []
            self.flushed = False

        def add(self, instance: object) -> None:
            self.added.append(instance)

        async def flush(self) -> None:
            self.flushed = True

    session = Session()

    owner = await _create_synthetic_owner(session)

    assert session.flushed is True
    assert len(session.added) == 1
    user = session.added[0]
    assert user.id == owner
    assert user.email == f"{owner}@example.test"


def test_old_schedule_payload_rejects_new_annual_fields() -> None:
    payload = {
        "name": "Annual insurance",
        "type": "expense",
        "account_id": uuid.uuid4(),
        "category_id": uuid.uuid4(),
        "currency": "PLN",
        "due_day": 20,
        "amount_method": "fixed",
        "fixed_amount_pln": 1_000,
        "cadence": "annual",
        "due_month": 11,
    }

    with pytest.raises(ValidationError, match="cadence"):
        ScheduledFinanceItemCreate(**payload)
    with pytest.raises(ValidationError, match="due_month"):
        ScheduledFinanceItemUpdate(due_month=11)


def test_candidate_recurring_migrations_are_present_in_their_original_chain() -> None:
    annual = _migration("b1c2d3e4f5a6_annual_scheduled_finance_items.py")
    conditional = _migration("c3d4e5f6a7b8_conditional_recurring_obligations.py")

    assert annual.revision == "b1c2d3e4f5a6"
    assert annual.down_revision == "a6b7c8d9e0f1"
    assert conditional.revision == "c3d4e5f6a7b8"
    assert conditional.down_revision == annual.revision


def test_conditional_obligation_timestamp_migration_is_the_only_alembic_head(monkeypatch) -> None:
    """Fails if the compatibility schema omits Base timestamps or forks Alembic."""
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "migrations"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_heads() == ["d4e5f6a7b8c9"]
    timestamps = _migration("d4e5f6a7b8c9_conditional_obligation_timestamps.py")
    assert timestamps.down_revision == "c3d4e5f6a7b8"

    columns = []

    class Recorder:
        def add_column(self, table, column):
            assert table == "conditional_recurring_obligations"
            columns.append(column)

    monkeypatch.setattr(timestamps, "op", Recorder())
    timestamps.upgrade()

    assert [
        (column.name, column.nullable, str(column.server_default.arg)) for column in columns
    ] == [
        ("created_at", False, "now()"),
        ("updated_at", False, "now()"),
    ]


def test_populated_timestamp_migration_downgrade_refuses_before_schema_changes(monkeypatch) -> None:
    migration = _migration("d4e5f6a7b8c9_conditional_obligation_timestamps.py")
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
async def test_timestamp_migration_uses_real_alembic_schema(
    owned_migration_database: migration_fixtures.MigrationDatabase,
) -> None:
    """Real Alembic preserves c3 data for the compatibility forecast at d4."""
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

    engine = create_async_engine(database.url)
    try:
        async with engine.connect() as connection:
            await verify_sqlalchemy(connection, database.permit)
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
            forecast = await get_cashflow_forecast(session, owner, today=date(2026, 11, 20))
            assert "conditional_obligation_unresolved" in forecast.excluded_obligation_reasons
    finally:
        await engine.dispose()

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


def test_legacy_monthly_filter_never_admits_annual_rows() -> None:
    from app.finance.recurring_rollback_compat import legacy_monthly_items

    monthly = SimpleNamespace(cadence="monthly", name="Rent")
    annual = SimpleNamespace(cadence="annual", name="Insurance")

    assert legacy_monthly_items([monthly, annual]) == [monthly]


def test_conditional_obligation_before_payday_hides_safe_limit_without_creating_money() -> None:
    from app.finance.recurring_rollback_compat import conditional_exclusion

    obligation = SimpleNamespace(
        id=uuid.uuid4(),
        name="Conditional EUR payment",
        condition_state="unknown",
        cadence="monthly",
        due_month=None,
        due_day=21,
        primary_amount_minor=10_000,
        primary_currency="EUR",
        fallback_amount_minor=None,
        fallback_currency="USD",
    )

    suggestion = conditional_exclusion(obligation, date(2026, 11, 21))  # type: ignore[arg-type]

    assert suggestion.amount_pln is None
    assert suggestion.amount_minor is None
    assert suggestion.included_in_forecast is False
    assert suggestion.exclusion_reasons == ["conditional_obligation_unresolved"]
    assert suggestion.due_date == date(2026, 11, 21)


def test_conditional_obligation_fixture_provides_id_for_the_post_migration_insert() -> None:
    from sqlalchemy import insert
    from sqlalchemy.dialects import postgresql

    obligation = _conditional_obligation_fixture()
    statement = insert(obligation.__table__).values(
        {
            column.name: getattr(obligation, column.name)
            for column in obligation.__table__.columns
            if column.name not in {"created_at", "updated_at"}
        }
    )
    compiled = str(statement.compile(dialect=postgresql.dialect()))

    assert isinstance(obligation.id, uuid.UUID)
    assert "INSERT INTO conditional_recurring_obligations (id," in compiled


def test_annual_schedule_is_an_explicit_non_numeric_exclusion_at_its_anchor() -> None:
    from app.finance.recurring_rollback_compat import (
        annual_schedule_exclusion,
        annual_schedule_occurrences,
    )

    annual = SimpleNamespace(
        id=uuid.uuid4(),
        name="Annual insurance",
        cadence="annual",
        due_month=11,
        due_day=21,
        type="expense",
        currency="PLN",
    )

    assert annual_schedule_occurrences(annual, start=date(2026, 11, 1), end=date(2027, 2, 1)) == [
        date(2026, 11, 21)
    ]
    suggestion = annual_schedule_exclusion(annual, date(2026, 11, 21), covered=False)
    covered = annual_schedule_exclusion(annual, date(2026, 11, 21), covered=True)

    assert suggestion.amount_pln is None
    assert suggestion.amount_minor is None
    assert suggestion.included_in_forecast is False
    assert suggestion.exclusion_reasons == ["annual_schedule_legacy_read_only"]
    assert covered.exclusion_reasons == [
        "annual_schedule_covered_by_financial_document_legacy_read_only"
    ]


@pytest.mark.asyncio
async def test_forecast_control_flow_keeps_current_month_annual_expense_visible(
    monkeypatch,
) -> None:
    """Regression: the monthly-loop terminal value must not start annual lookup."""
    from app.finance import cashflow
    from app.finance.bill_forecast import BillProjection

    owner = uuid.uuid4()
    annual = SimpleNamespace(
        id=uuid.uuid4(),
        name="Annual insurance",
        type="expense",
        currency="PLN",
        cadence="annual",
        due_month=11,
        due_day=21,
        is_active=True,
    )

    class Result:
        def __init__(self, *, scalar=None, rows=()):
            self.scalar = scalar
            self.rows = list(rows)

        def scalar_one_or_none(self):
            return self.scalar

        def scalars(self):
            return iter(self.rows)

        def all(self):
            return self.rows

    class Session:
        def __init__(self):
            self.results = iter(
                [
                    Result(
                        scalar=SimpleNamespace(
                            payday_day=28,
                            forecast_horizon_days=8,
                            overdue_grace_days=3,
                        )
                    ),
                    Result(rows=[]),  # conditional obligations
                    Result(rows=[annual]),  # annual schedules
                    Result(rows=[]),  # annual coverage
                ]
            )

        async def execute(self, _statement):
            return next(self.results)

    async def no_monthly_items(_db, _owner):
        return []

    async def empty_bill_projection(_db, _owner, *, today, horizon_end):
        return BillProjection(
            entries=[], day_changes_pln={}, exclusions=[], covered_occurrences=set()
        )

    async def no_actuals(*_args, **_kwargs):
        return {}, {}

    async def zero_balance(_db, _owner):
        return 0

    async def empty_budget(*_args, **_kwargs):
        return SimpleNamespace(total_budget_pln=0, total_spent_pln=0, remaining_pln=0)

    monkeypatch.setattr(cashflow, "get_scheduled_items", no_monthly_items)
    monkeypatch.setattr("app.finance.bill_forecast.project_bill_cashflows", empty_bill_projection)
    monkeypatch.setattr(cashflow, "_forecast_actuals", no_actuals)
    monkeypatch.setattr(cashflow, "_budget_balance", zero_balance)
    monkeypatch.setattr(cashflow, "get_budget_status", empty_budget)

    forecast = await cashflow.get_cashflow_forecast(Session(), owner, today=date(2026, 11, 20))

    assert [(item.name, item.due_date, item.amount_pln) for item in forecast.suggestions] == [
        ("Annual insurance", date(2026, 11, 21), None)
    ]
    assert forecast.safe_daily_limit_pln is None


@pytest.mark.asyncio
async def test_forecast_control_flow_keeps_covered_annual_and_bill_without_double_counting(
    monkeypatch,
) -> None:
    """Coverage must retain the annual uncertainty while the bill supplies one amount."""
    from app.finance import cashflow
    from app.finance.bill_forecast import BillProjection
    from app.finance.schemas import CashflowSuggestion

    owner = uuid.uuid4()
    annual_id = uuid.uuid4()
    bill_id = uuid.uuid4()
    annual = SimpleNamespace(
        id=annual_id,
        name="Annual insurance",
        type="expense",
        currency="PLN",
        cadence="annual",
        due_month=11,
        due_day=21,
        is_active=True,
    )
    bill = CashflowSuggestion(
        source="financial_document",
        source_key=f"financial-document:{bill_id}",
        financial_document_id=bill_id,
        name="Insurance bill",
        type="expense",
        due_date=date(2026, 11, 21),
        amount_minor=100_000,
        currency="PLN",
        amount_pln=100_000,
        status="due",
        included_in_forecast=True,
    )

    class Result:
        def __init__(self, *, scalar=None, rows=()):
            self.scalar = scalar
            self.rows = list(rows)

        def scalar_one_or_none(self):
            return self.scalar

        def scalars(self):
            return iter(self.rows)

        def all(self):
            return self.rows

    class Session:
        def __init__(self):
            self.results = iter(
                [
                    Result(
                        scalar=SimpleNamespace(
                            payday_day=28,
                            forecast_horizon_days=8,
                            overdue_grace_days=3,
                        )
                    ),
                    Result(rows=[]),
                    Result(rows=[annual]),
                    Result(rows=[(annual_id, date(2026, 11, 21))]),
                ]
            )

        async def execute(self, _statement):
            return next(self.results)

    async def no_monthly_items(_db, _owner):
        return []

    async def bill_projection(_db, _owner, *, today, horizon_end):
        return BillProjection(
            entries=[bill],
            day_changes_pln={date(2026, 11, 21): -100_000},
            exclusions=[],
            covered_occurrences={(annual_id, date(2026, 11, 21))},
        )

    async def no_actuals(*_args, **_kwargs):
        return {}, {}

    async def zero_balance(_db, _owner):
        return 200_000

    async def empty_budget(*_args, **_kwargs):
        return SimpleNamespace(total_budget_pln=0, total_spent_pln=0, remaining_pln=0)

    monkeypatch.setattr(cashflow, "get_scheduled_items", no_monthly_items)
    monkeypatch.setattr("app.finance.bill_forecast.project_bill_cashflows", bill_projection)
    monkeypatch.setattr(cashflow, "_forecast_actuals", no_actuals)
    monkeypatch.setattr(cashflow, "_budget_balance", zero_balance)
    monkeypatch.setattr(cashflow, "get_budget_status", empty_budget)

    forecast = await cashflow.get_cashflow_forecast(Session(), owner, today=date(2026, 11, 20))

    assert [
        (item.source, item.amount_pln, item.exclusion_reasons) for item in forecast.suggestions
    ] == [
        (
            "annual_scheduled_item",
            None,
            ["annual_schedule_covered_by_financial_document_legacy_read_only"],
        ),
        ("financial_document", 100_000, []),
    ]
    assert forecast.safe_daily_limit_pln is None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_old_schedule_routes_hide_and_refuse_to_mutate_annual_rows(db_session) -> None:
    from app.finance.models import ScheduledFinanceItem
    from app.finance.schemas import AccountCreate, CategoryCreate
    from app.finance.service import (
        create_account,
        create_category,
        delete_scheduled_item,
        get_scheduled_items,
        update_scheduled_item,
    )

    owner = await _create_synthetic_owner(db_session)
    account = await create_account(
        db_session, owner, AccountCreate(name="Account", type="checking")
    )
    category = await create_category(
        db_session, owner, CategoryCreate(name="Insurance", type="expense")
    )
    annual = ScheduledFinanceItem(
        user_id=owner,
        name="Annual insurance",
        type="expense",
        account_id=account.id,
        category_id=category.id,
        currency="PLN",
        cadence="annual",
        due_month=11,
        due_day=20,
        amount_method="fixed",
        fixed_amount_pln=1_000,
        is_active=True,
    )
    db_session.add(annual)
    await db_session.flush()

    assert await get_scheduled_items(db_session, owner) == []
    assert (
        await update_scheduled_item(
            db_session, owner, annual.id, ScheduledFinanceItemUpdate(name="Lost record")
        )
        is None
    )
    assert await delete_scheduled_item(db_session, owner, annual.id) is False
    await db_session.refresh(annual)
    assert annual.name == "Annual insurance"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_conditional_obligation_before_payday_suppresses_safe_limit(db_session) -> None:
    from app.finance.models import FinanceSettings
    from app.finance.schemas import AccountCreate
    from app.finance.service import create_account, get_cashflow_forecast

    owner = await _create_synthetic_owner(db_session)
    eur_account = await create_account(
        db_session, owner, AccountCreate(name="EUR", type="checking", currency="EUR")
    )
    usd_account = await create_account(
        db_session, owner, AccountCreate(name="USD", type="checking", currency="USD")
    )
    db_session.add(
        FinanceSettings(user_id=owner, payday_day=28, forecast_horizon_days=8, overdue_grace_days=3)
    )
    db_session.add(
        _conditional_obligation_fixture(
            user_id=owner,
            primary_account_id=eur_account.id,
            fallback_account_id=usd_account.id,
        )
    )
    await db_session.flush()

    forecast = await get_cashflow_forecast(db_session, owner, today=date(2026, 11, 20))

    assert forecast.safe_daily_limit_pln is None
    assert forecast.has_excluded_obligations_before_payday is True
    assert "conditional_obligation_unresolved" in forecast.excluded_obligation_reasons
    assert forecast.suggestions[-1].amount_pln is None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_annual_expense_before_payday_is_visible_but_hides_safe_limit(db_session) -> None:
    from app.finance.models import FinanceSettings, ScheduledFinanceItem
    from app.finance.schemas import AccountCreate, CategoryCreate
    from app.finance.service import (
        create_account,
        create_category,
        get_cashflow_forecast,
    )

    owner = await _create_synthetic_owner(db_session)
    account = await create_account(
        db_session, owner, AccountCreate(name="Account", type="checking")
    )
    category = await create_category(
        db_session, owner, CategoryCreate(name="Insurance", type="expense")
    )
    db_session.add(
        FinanceSettings(user_id=owner, payday_day=28, forecast_horizon_days=8, overdue_grace_days=3)
    )
    db_session.add(
        ScheduledFinanceItem(
            user_id=owner,
            name="Annual insurance",
            type="expense",
            account_id=account.id,
            category_id=category.id,
            currency="PLN",
            cadence="annual",
            due_month=11,
            due_day=21,
            amount_method="fixed",
            fixed_amount_pln=100_000,
            is_active=True,
        )
    )
    await db_session.flush()

    forecast = await get_cashflow_forecast(db_session, owner, today=date(2026, 11, 20))
    annual = next(item for item in forecast.suggestions if item.source == "annual_scheduled_item")

    assert annual.due_date == date(2026, 11, 21)
    assert annual.amount_pln is None
    assert annual.included_in_forecast is False
    assert annual.exclusion_reasons == ["annual_schedule_legacy_read_only"]
    assert forecast.safe_daily_limit_pln is None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_covered_annual_occurrence_remains_visible_without_double_counting(
    db_session,
) -> None:
    from test_bill_payments import setup_bill

    from app.finance.models import (
        FinanceSettings,
        RecurringOccurrenceCoverage,
        ScheduledFinanceItem,
    )
    from app.finance.schemas import AccountCreate, CategoryCreate
    from app.finance.service import (
        create_account,
        create_category,
        get_cashflow_forecast,
    )

    owner = await _create_synthetic_owner(db_session)
    account = await create_account(
        db_session, owner, AccountCreate(name="Account", type="checking")
    )
    category = await create_category(
        db_session, owner, CategoryCreate(name="Insurance", type="expense")
    )
    annual = ScheduledFinanceItem(
        user_id=owner,
        name="Annual insurance",
        type="expense",
        account_id=account.id,
        category_id=category.id,
        currency="PLN",
        cadence="annual",
        due_month=11,
        due_day=21,
        amount_method="fixed",
        fixed_amount_pln=100_000,
        is_active=True,
    )
    bill = await setup_bill(db_session, owner, amount=100_000)
    bill.due_date = date(2026, 11, 21)
    bill.payment_account_id = account.id
    bill.category_id = category.id
    bill.declaration = "payable"
    db_session.add(
        FinanceSettings(user_id=owner, payday_day=28, forecast_horizon_days=8, overdue_grace_days=3)
    )
    db_session.add(annual)
    await db_session.flush()
    db_session.add(
        RecurringOccurrenceCoverage(
            user_id=owner,
            scheduled_item_id=annual.id,
            occurrence_date=date(2026, 11, 21),
            financial_document_id=bill.id,
        )
    )
    await db_session.flush()

    forecast = await get_cashflow_forecast(db_session, owner, today=date(2026, 11, 20))
    annual_entries = [
        item for item in forecast.suggestions if item.source == "annual_scheduled_item"
    ]
    bill_entries = [item for item in forecast.suggestions if item.financial_document_id == bill.id]

    assert len(annual_entries) == 1
    assert annual_entries[0].amount_pln is None
    assert annual_entries[0].exclusion_reasons == [
        "annual_schedule_covered_by_financial_document_legacy_read_only"
    ]
    assert [item.amount_pln for item in bill_entries] == [100_000]
    assert forecast.safe_daily_limit_pln is None
