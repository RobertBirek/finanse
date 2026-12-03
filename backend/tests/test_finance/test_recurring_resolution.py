from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import select

from app.finance.cashflow import create_scheduled_item, get_cashflow_forecast
from app.finance.categorization import _write_category_parts
from app.finance.categorization_context import CategorizationError, load_context
from app.finance.document_guards import guard_allocated_transaction_change
from app.finance.models import BudgetHistoryStart, FinancialTransaction
from app.finance.recurring_resolution import (
    ResolutionInput,
    candidates_for_occurrence,
    clear_resolution,
    resolve_occurrence,
)
from app.finance.schemas import AccountCreate, CategoryCreate
from app.finance.service import create_account, create_category
from tests.test_finance.test_bill_payments import create_owner
from tests.test_finance.test_cashflow import create_expense, scheduled_item_data

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_resolution_reserves_payment_is_idempotent_and_reversible(db_session, monkeypatch):
    today, due = date(2026, 3, 1), date(2026, 2, 28)
    monkeypatch.setattr("app.finance.cashflow._local_today", lambda: today)
    if await db_session.scalar(select(BudgetHistoryStart.id)) is None:
        db_session.add(
            BudgetHistoryStart(
                id=UUID("00000000-0000-0000-0000-000000000001"), effective_month=date(2026, 2, 1)
            )
        )
    owner = await create_owner(db_session)
    other = await create_owner(db_session)
    account = await create_account(db_session, owner, AccountCreate(name="Konto", type="checking"))
    category = await create_category(
        db_session, owner, CategoryCreate(name="Czynsz", type="expense")
    )
    first = await create_scheduled_item(
        db_session, owner, scheduled_item_data(account.id, category.id, due_day=28)
    )
    second = await create_scheduled_item(
        db_session, owner, scheduled_item_data(account.id, category.id, due_day=28)
    )
    await create_expense(db_session, owner, account.id, category.id, 4000, date(2026, 2, 27))
    transaction = await db_session.scalar(
        select(FinancialTransaction).where(FinancialTransaction.user_id == owner)
    )
    assert transaction is not None
    assert [
        candidate.transaction_id
        for candidate in await candidates_for_occurrence(db_session, owner, first.id, due)
    ] == [transaction.id]
    with pytest.raises(LookupError):
        await candidates_for_occurrence(db_session, other, first.id, due)
    decision = ResolutionInput(decision="linked", transaction_id=transaction.id)
    await resolve_occurrence(db_session, owner, first.id, due, decision)
    await resolve_occurrence(db_session, owner, first.id, due, decision)
    result = await get_cashflow_forecast(db_session, owner, today=today)
    rows = {row.scheduled_item_id: row for row in result.suggestions if row.due_date == due}
    assert rows[first.id].actual_transaction_id == transaction.id
    assert rows[first.id].resolution == "linked"
    assert rows[second.id].status == "overdue"
    assert rows[second.id].included_in_forecast
    with pytest.raises(ValueError, match="powiązanie"):
        await guard_allocated_transaction_change(
            db_session, owner, transaction.id, {"delete": True}
        )
    context = await load_context(db_session, owner, transaction.id, lock=True)
    assert not context.eligibility().allowed
    with pytest.raises(CategorizationError, match="powiązanie"):
        await _write_category_parts(db_session, context, [])
    assert not await clear_resolution(db_session, other, first.id, due)
    assert await clear_resolution(db_session, owner, first.id, due)
    rows = [
        row
        for row in (await get_cashflow_forecast(db_session, owner, today=today)).suggestions
        if row.due_date == due
    ]
    assert all(row.status == "match_uncertain" for row in rows)
    await resolve_occurrence(
        db_session, owner, first.id, due, ResolutionInput(decision="not_performed")
    )
    rows_by_item = {
        row.scheduled_item_id: row
        for row in (await get_cashflow_forecast(db_session, owner, today=today)).suggestions
        if row.due_date == due
    }
    assert rows_by_item[first.id].resolution == "not_performed"
    assert rows_by_item[first.id].included_in_forecast
    assert rows_by_item[second.id].actual_transaction_id == transaction.id


async def test_concurrent_occurrences_cannot_claim_same_payment(db_session, monkeypatch):
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker

    today, due = date(2026, 3, 1), date(2026, 2, 28)
    monkeypatch.setattr("app.finance.cashflow._local_today", lambda: today)
    if await db_session.scalar(select(BudgetHistoryStart.id)) is None:
        db_session.add(
            BudgetHistoryStart(
                id=UUID("00000000-0000-0000-0000-000000000001"), effective_month=date(2026, 2, 1)
            )
        )
    owner = await create_owner(db_session)
    account = await create_account(db_session, owner, AccountCreate(name="Konto", type="checking"))
    category = await create_category(
        db_session, owner, CategoryCreate(name="Czynsz", type="expense")
    )
    first = await create_scheduled_item(
        db_session, owner, scheduled_item_data(account.id, category.id, due_day=28)
    )
    second = await create_scheduled_item(
        db_session, owner, scheduled_item_data(account.id, category.id, due_day=28)
    )
    await create_expense(db_session, owner, account.id, category.id, 4000, date(2026, 2, 27))
    transaction = await db_session.scalar(
        select(FinancialTransaction).where(FinancialTransaction.user_id == owner)
    )
    assert transaction is not None and db_session.bind is not None
    transaction_id, first_id, second_id = transaction.id, first.id, second.id
    await db_session.commit()
    factory = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def resolve(item_id):
        async with factory() as session:
            try:
                await resolve_occurrence(
                    session,
                    owner,
                    item_id,
                    due,
                    ResolutionInput(decision="linked", transaction_id=transaction_id),
                )
                await session.commit()
                return "accepted"
            except ValueError:
                await session.rollback()
                return "conflict"

    assert sorted(await asyncio.gather(resolve(first_id), resolve(second_id))) == [
        "accepted",
        "conflict",
    ]
