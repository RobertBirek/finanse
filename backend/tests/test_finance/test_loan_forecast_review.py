"""Installment comparisons cannot imply a confirmed payment or coverage."""

import uuid
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance import service
from app.finance.cashflow_projection import project_cashflow
from app.finance.cashflow_scenario import simulate_expense
from app.finance.cashflow_schemas import (
    CashflowBudgetSummary,
    CashflowSuggestion,
    ForecastInstallment,
)
from app.finance.loan_forecast_review import _candidates
from app.finance.loan_schemas import LoanCreate, LoanInstallmentCreate
from app.finance.schemas import AccountCreate, CategoryCreate, PostingCreate, TransactionCreate
from tests.test_finance.test_cashflow import scheduled_item_data

TODAY = date(2026, 1, 1)


def test_same_day_and_amount_only_suggest_possible_recurring_expenses() -> None:
    account, plan = uuid.uuid4(), uuid.uuid4()
    item = CashflowSuggestion(
        scheduled_item_id=plan,
        source_key="a",
        name="Plan",
        type="expense",
        due_date=TODAY,
        amount_pln=60000,
        included_in_forecast=True,
        status="due",
    )
    items = [item, item.model_copy(update={"source_key": "b", "scheduled_item_id": uuid.uuid4()})]
    accounts = {plan: account, items[1].scheduled_item_id: account}
    for change in (
        {"currency": "EUR"},
        {"included_in_forecast": False},
        {"type": "income"},
        {"scheduled_item_id": uuid.uuid4()},
        {"amount_pln": None},
    ):
        items.append(item.model_copy(update={"source_key": "excluded", **change}))
    bill = uuid.uuid4()
    items.append(
        CashflowSuggestion(
            source="financial_document",
            financial_document_id=bill,
            name="Invoice",
            source_key="c",
            type="expense",
            due_date=TODAY,
            amount_pln=60000,
            included_in_forecast=True,
            status="due",
        )
    )
    assert _candidates(items, accounts, {bill: account}) == {
        (account, TODAY, 60000): {"a", "b", "c"}
    }


def test_installment_constrains_daily_limit_and_scenario_without_mutating_inputs() -> None:
    tomorrow = date(2026, 1, 2)
    changes = {TODAY: 0, tomorrow: 0}
    row = ForecastInstallment(
        installment_id=uuid.uuid4(),
        loan_id=uuid.uuid4(),
        loan_name="Loan",
        due_date=tomorrow,
        remaining_pln=60001,
        status="included",
    )
    forecast = project_cashflow(
        today=TODAY,
        last_payday=date(2025, 12, 3),
        next_payday=date(2026, 1, 3),
        horizon_end=tomorrow,
        opening_balance=100000,
        day_changes=changes,
        suggestions=[],
        budgets=CashflowBudgetSummary(total_budget_pln=0, total_spent_pln=0, remaining_pln=0),
        installments=[row],
    )
    assert forecast.safe_daily_limit_pln == 19999
    result = simulate_expense(forecast, expense_date=TODAY, amount_pln_minor=40000)
    assert result.baseline_minimum.projected_balance_pln == 39999
    assert result.scenario_minimum.projected_balance_pln == -1
    assert result.first_negative_date == tomorrow
    assert forecast.days[-1].projected_balance_pln == 39999
    assert changes == {TODAY: 0, tomorrow: 0}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_partial_payment_owner_and_payday_boundary(db_session: AsyncSession) -> None:
    owner = uuid.uuid4()
    debt = await service.create_account(
        db_session, owner, AccountCreate(name="Debt", type="credit")
    )
    payer = await service.create_account(
        db_session, owner, AccountCreate(name="Payer", type="checking")
    )
    loan = await service.create_loan(
        db_session, owner, LoanCreate(name="Loan", account_id=debt.id, payment_account_id=payer.id)
    )
    installments = [
        await service.create_loan_installment(
            db_session,
            owner,
            loan.id,
            LoanInstallmentCreate(
                number=n, due_date=due, principal_pln=90000, interest_pln=9000, fees_pln=1000
            ),
        )
        for n, due in enumerate([TODAY, date(2026, 1, 10)], start=1)
    ]
    installment = installments[0]
    transfer = await service.create_transaction(
        db_session,
        owner,
        TransactionCreate(
            description="Partial",
            type="transfer",
            transaction_date=TODAY,
            postings=[
                PostingCreate(
                    account_id=payer.id,
                    source_amount=40000,
                    base_amount_pln=40000,
                    direction="debit",
                ),
                PostingCreate(
                    account_id=debt.id,
                    source_amount=40000,
                    base_amount_pln=40000,
                    direction="credit",
                ),
            ],
        ),
    )
    await service.link_loan_payment(db_session, owner, loan.id, installment.id, transfer.id)
    other = await service.get_cashflow_forecast(db_session, uuid.uuid4(), today=TODAY)
    assert other.loan_installments == []
    result = await service.get_cashflow_forecast(db_session, owner, today=TODAY)
    first, payday = result.loan_installments
    assert first.installment_id == installment.id
    assert first.status == "included" and first.remaining_pln == 60000
    assert payday.due_date == result.next_payday
    assert result.projected_balance_before_next_payday_pln == result.opening_balance_pln - 60000
    assert result.days[-1].projected_balance_pln == result.opening_balance_pln - 160000
    category = await service.create_category(
        db_session, owner, CategoryCreate(name="Rata", type="expense")
    )
    await service.create_scheduled_item(
        db_session,
        owner,
        scheduled_item_data(payer.id, category.id, due_day=10, fixed_amount_pln=100000),
    )
    later = await service.get_cashflow_forecast(db_session, owner, today=TODAY)
    assert later.loan_installments[1].status == "possible_duplicate"
    assert later.has_excluded_obligations and not later.has_excluded_obligations_before_payday
    assert later.safe_daily_limit_pln is not None
    assert later.days == result.days
    await service.create_scheduled_item(
        db_session,
        owner,
        scheduled_item_data(payer.id, category.id, due_day=1, fixed_amount_pln=60000),
    )
    conflict = await service.get_cashflow_forecast(db_session, owner, today=TODAY)
    assert conflict.loan_installments[0].status == "possible_duplicate"
    assert conflict.safe_daily_limit_pln is None
    assert conflict.days == result.days
    assert conflict.excluded_obligation_reasons == ["loan_possible_duplicate"]
    detail = await service.get_loan(db_session, owner, loan.id)
    assert detail is not None and detail.paid_pln == 40000
