"""Read-only comparison of unpaid installments and projected recurring expenses.

A candidate is never proof of coverage. This review cannot change balances,
create links or authorize a higher daily limit.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.cashflow import get_cashflow_forecast
from app.finance.cashflow_schemas import CashflowSuggestion
from app.finance.loan_schedule_projection import active_installment_predicate
from app.finance.models import (
    FinancialTransaction,
    LoanAgreement,
    LoanInstallment,
    LoanPaymentLink,
    Posting,
    ScheduledFinanceItem,
)


@dataclass(frozen=True)
class InstallmentReview:
    installment_id: UUID
    due_date: date
    remaining_pln: int
    possible_occurrences: tuple[str, ...]


def _candidates(
    suggestions: list[CashflowSuggestion], accounts: dict[UUID, UUID]
) -> dict[tuple[UUID, date, int], set[str]]:
    index: dict[tuple[UUID, date, int], set[str]] = defaultdict(set)
    for entry in suggestions:
        if (
            entry.source == "recurring"
            and entry.type == "expense"
            and entry.currency == "PLN"
            and entry.included_in_forecast
            and entry.due_date is not None
            and entry.amount_pln is not None
            and entry.source_key
            and entry.scheduled_item_id in accounts
            and entry.scheduled_item_id is not None
        ):
            account = accounts[entry.scheduled_item_id]
            index[account, entry.due_date, entry.amount_pln].add(entry.source_key)
    return dict(index)


async def review_upcoming_installments(
    db: AsyncSession, user_id: UUID, *, today: date
) -> list[InstallmentReview]:
    """Review only future and current dues inside the forecast, excluding payday."""
    forecast = await get_cashflow_forecast(db, user_id, today=today)
    if not forecast.days:
        return []
    accounts = dict(
        (
            await db.execute(
                select(ScheduledFinanceItem.id, ScheduledFinanceItem.account_id).where(
                    ScheduledFinanceItem.user_id == user_id,
                    ScheduledFinanceItem.is_active.is_(True),
                    ScheduledFinanceItem.type == "expense",
                    ScheduledFinanceItem.currency == "PLN",
                )
            )
        )
        .tuples()
        .all()
    )
    index = _candidates(forecast.suggestions, accounts)
    paid = (
        select(func.coalesce(func.sum(Posting.base_amount_pln), 0))
        .select_from(LoanPaymentLink)
        .join(FinancialTransaction, FinancialTransaction.id == LoanPaymentLink.transaction_id)
        .join(Posting, Posting.transaction_id == FinancialTransaction.id)
        .where(
            LoanPaymentLink.user_id == user_id,
            FinancialTransaction.user_id == user_id,
            LoanPaymentLink.installment_id == LoanInstallment.id,
            Posting.account_id == LoanAgreement.payment_account_id,
            Posting.direction == "debit",
        )
        .correlate(LoanInstallment, LoanAgreement)
        .scalar_subquery()
    )
    remaining = (
        LoanInstallment.principal_pln
        + LoanInstallment.interest_pln
        + LoanInstallment.fees_pln
        - paid
    )
    rows = await db.execute(
        select(
            LoanInstallment.id,
            LoanInstallment.due_date,
            LoanAgreement.payment_account_id,
            remaining,
        )
        .join(LoanAgreement, LoanAgreement.id == LoanInstallment.loan_id)
        .where(
            LoanAgreement.user_id == user_id,
            LoanAgreement.is_active.is_(True),
            LoanInstallment.user_id == user_id,
            active_installment_predicate(),
            LoanInstallment.due_date >= today,
            LoanInstallment.due_date <= forecast.days[-1].date,
            LoanInstallment.due_date < forecast.next_payday,
        )
        .order_by(LoanInstallment.due_date, LoanInstallment.id)
    )
    return [
        InstallmentReview(
            i, due, int(amount), tuple(sorted(index.get((account, due, int(amount)), set())))
        )
        for i, due, account, amount in rows
        if amount > 0
    ]
