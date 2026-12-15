"""Project outstanding installments without creating payments or inferred links."""

from collections import defaultdict
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.cashflow_schemas import CashflowSuggestion, ForecastInstallment
from app.finance.loan_schedule_projection import active_installment_predicate
from app.finance.models import (
    Account,
    FinancialTransaction,
    LoanAgreement,
    LoanInstallment,
    LoanPaymentLink,
    Posting,
)


def _candidates(
    suggestions: list[CashflowSuggestion],
    accounts: dict[UUID, UUID],
    bill_accounts: dict[UUID, UUID],
) -> dict[tuple[UUID, date, int], set[str]]:
    index: dict[tuple[UUID, date, int], set[str]] = defaultdict(set)
    for entry in suggestions:
        if (
            entry.type != "expense"
            or entry.currency != "PLN"
            or not entry.included_in_forecast
            or entry.due_date is None
            or entry.amount_pln is None
            or not entry.source_key
        ):
            continue
        if entry.source == "recurring":
            if entry.scheduled_item_id is None or entry.scheduled_item_id not in accounts:
                continue
            payer = accounts[entry.scheduled_item_id]
        elif (
            entry.source == "financial_document"
            and entry.financial_document_id in bill_accounts
            and entry.financial_document_id is not None
        ):
            payer = bill_accounts[entry.financial_document_id]
        else:
            continue
        index[payer, entry.due_date, entry.amount_pln].add(entry.source_key)
    return dict(index)


async def review_upcoming_installments(
    db: AsyncSession,
    user_id: UUID,
    *,
    today: date,
    horizon_end: date,
    suggestions: list[CashflowSuggestion],
    accounts: dict[UUID, UUID],
    bill_accounts: dict[UUID, UUID],
) -> list[ForecastInstallment]:
    index = _candidates(suggestions, accounts, bill_accounts)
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

    total = LoanInstallment.principal_pln + LoanInstallment.interest_pln + LoanInstallment.fees_pln
    rows = await db.execute(
        select(
            LoanInstallment.id,
            LoanInstallment.due_date,
            LoanAgreement.id,
            LoanAgreement.name,
            Account.id,
            Account.is_active,
            Account.is_budget_account,
            Account.currency,
            total,
            paid,
        )
        .select_from(LoanInstallment)
        .join(LoanAgreement, LoanAgreement.id == LoanInstallment.loan_id)
        .join(Account, Account.id == LoanAgreement.payment_account_id)
        .where(
            LoanAgreement.user_id == user_id,
            Account.user_id == user_id,
            LoanAgreement.is_active.is_(True),
            LoanInstallment.user_id == user_id,
            active_installment_predicate(),
            LoanInstallment.due_date.between(today, horizon_end),
        )
        .order_by(LoanInstallment.due_date, LoanInstallment.id)
    )
    result = []
    for item, due, loan, name, payer, active, budget, currency, original, settled in rows:
        remaining = original - int(settled)
        if remaining <= 0:
            continue
        # A recurring plan may still carry the original total after a partial payment.
        matches = sorted(
            {
                key
                for amount in {remaining, original}
                for key in index.get((payer, due, amount), set())
            }
        )
        result.append(
            ForecastInstallment(
                loan_id=loan,
                loan_name=name,
                installment_id=item,
                due_date=due,
                remaining_pln=remaining,
                possible_sources=matches,
                status="account_unavailable"
                if not active or not budget or currency != "PLN"
                else "possible_duplicate"
                if matches
                else "included",
            )
        )
    return result
