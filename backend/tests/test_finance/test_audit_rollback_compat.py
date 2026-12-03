"""Old UI with target-schema safety rules on a disposable migrated database."""

from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import select

from app.finance.budgets import create_budget, delete_budget, get_budgets, update_budget
from app.finance.cashflow import create_scheduled_item, get_cashflow_forecast
from app.finance.dates import _add_month
from app.finance.models import (
    BudgetHistoryStart,
    FinancialTransaction,
    RecurringOccurrenceResolution,
)
from app.finance.schemas import (
    AccountCreate,
    CategoryBudgetCreate,
    CategoryBudgetUpdate,
    CategoryCreate,
)
from app.finance.service import create_account, create_category, delete_transaction
from tests.test_finance.test_bill_payments import create_owner
from tests.test_finance.test_cashflow import create_expense, scheduled_item_data

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_old_interface_preserves_budget_versions_and_linked_transactions(
    db_session, monkeypatch
):
    start = await db_session.scalar(select(BudgetHistoryStart.effective_month))
    if start is None:
        start = date(2026, 1, 1)
        db_session.add(
            BudgetHistoryStart(
                id=UUID("00000000-0000-0000-0000-000000000001"), effective_month=start
            )
        )
    today, next_month = start.replace(day=10), _add_month(start)
    monkeypatch.setattr("app.finance.budgets._local_today", lambda: today)
    owner = await create_owner(db_session)
    category = await create_category(
        db_session, owner, CategoryCreate(name="Czynsz", type="expense")
    )
    account = await create_account(db_session, owner, AccountCreate(name="Konto", type="checking"))
    budget = await create_budget(
        db_session, owner, CategoryBudgetCreate(category_id=category.id, amount_pln=1000)
    )
    await update_budget(
        db_session,
        owner,
        budget.id,
        CategoryBudgetUpdate(amount_pln=2000, effective_month=next_month),
    )
    await update_budget(db_session, owner, budget.id, CategoryBudgetUpdate(amount_pln=1500))
    assert (await get_budgets(db_session, owner, start))[0].amount_pln == 1500
    assert (await get_budgets(db_session, owner, next_month))[0].amount_pln == 2000
    item = await create_scheduled_item(
        db_session, owner, scheduled_item_data(account.id, category.id, due_day=9)
    )
    await create_expense(db_session, owner, account.id, category.id, 4000, today)
    transaction = await db_session.scalar(
        select(FinancialTransaction).where(FinancialTransaction.user_id == owner)
    )
    assert transaction is not None
    db_session.add(
        RecurringOccurrenceResolution(
            user_id=owner,
            scheduled_item_id=item.id,
            occurrence_date=today.replace(day=9),
            decision="linked",
            transaction_id=transaction.id,
        )
    )
    await db_session.flush()
    forecast = await get_cashflow_forecast(db_session, owner, today=today)
    assert (
        next(
            row for row in forecast.suggestions if row.scheduled_item_id == item.id
        ).actual_transaction_id
        == transaction.id
    )
    with pytest.raises(ValueError, match="powiązanie"):
        await delete_transaction(db_session, owner, transaction.id)
    assert await delete_budget(db_session, owner, budget.id)
    assert not await get_budgets(db_session, owner, start)
    assert (await get_budgets(db_session, owner, next_month))[0].amount_pln == 2000


async def test_old_interface_protects_account_reconciliation_history(db_session):
    from app.finance.models import BalanceReconciliationRecord
    from app.finance.service import delete_account

    owner = await create_owner(db_session)
    account = await create_account(db_session, owner, AccountCreate(name="Puste", type="checking"))
    db_session.add(
        BalanceReconciliationRecord(
            user_id=owner,
            account_id=account.id,
            day=date(2026, 12, 3),
            currency="PLN",
            ledger_minor=0,
            statement_minor=0,
            fingerprint="0" * 64,
        )
    )
    await db_session.flush()
    with pytest.raises(ValueError, match="Account has records"):
        await delete_account(db_session, owner, account.id)
