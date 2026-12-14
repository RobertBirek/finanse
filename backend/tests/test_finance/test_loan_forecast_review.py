"""Installment comparisons cannot imply a confirmed payment or coverage."""

import uuid
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance import service
from app.finance.cashflow_schemas import CashflowSuggestion
from app.finance.loan_forecast_review import (
    InstallmentReview,
    _candidates,
    review_upcoming_installments,
)
from app.finance.loan_schemas import LoanCreate, LoanInstallmentCreate
from app.finance.schemas import AccountCreate, PostingCreate, TransactionCreate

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
    assert _candidates(items, accounts) == {(account, TODAY, 60000): {"a", "b"}}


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
    assert await review_upcoming_installments(db_session, uuid.uuid4(), today=TODAY) == []
    assert await review_upcoming_installments(db_session, owner, today=TODAY) == [
        InstallmentReview(installment.id, TODAY, 60000, ())
    ]
