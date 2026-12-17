"""Read-only suggestions. Only explicit confirmation creates payment links."""

import hashlib
import json
from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import Subquery

from app.finance.allegro_pay_models import AllegroPayAllocation
from app.finance.dates import _local_today
from app.finance.loan_payment_dates import payment_dates
from app.finance.loan_schemas import (
    LoanInstallmentResponse,
    LoanPaymentCandidate,
    PaymentMatch,
    PaymentProposal,
)
from app.finance.models import FinancialTransaction, LoanAgreement, LoanPaymentLink, Posting


class StalePaymentMatch(ValueError):
    pass


def eligible_transfers(loan: LoanAgreement) -> Subquery:
    debit = Posting.__table__.alias("loan_payment_debit")
    credit = Posting.__table__.alias("loan_payment_credit")
    conditions = [
        FinancialTransaction.user_id == loan.user_id,
        FinancialTransaction.type == "transfer",
        FinancialTransaction.is_pending.is_(False),
        FinancialTransaction.date <= _local_today(),
        ~select(LoanPaymentLink.id)
        .where(LoanPaymentLink.transaction_id == FinancialTransaction.id)
        .exists(),
        debit.c.transaction_id == FinancialTransaction.id,
        credit.c.transaction_id == FinancialTransaction.id,
        debit.c.account_id == loan.payment_account_id,
        debit.c.direction == "debit",
        debit.c.category_id.is_(None),
        credit.c.account_id == loan.account_id,
        credit.c.direction == "credit",
        credit.c.category_id.is_(None),
        debit.c.source_currency == "PLN",
        credit.c.source_currency == "PLN",
        debit.c.source_amount == debit.c.base_amount_pln,
        credit.c.source_amount == credit.c.base_amount_pln,
        debit.c.fx_rate == 1,
        credit.c.fx_rate == 1,
        debit.c.base_amount_pln == credit.c.base_amount_pln,
        debit.c.base_amount_pln > 0,
        ~select(AllegroPayAllocation.id)
        .where(AllegroPayAllocation.transaction_id == FinancialTransaction.id)
        .exists(),
        select(func.count(Posting.id))
        .where(Posting.transaction_id == FinancialTransaction.id)
        .scalar_subquery()
        == 2,
    ]
    return (
        select(
            FinancialTransaction.id,
            FinancialTransaction.created_at,
            FinancialTransaction.date,
            FinancialTransaction.description,
            debit.c.base_amount_pln,
        )
        .select_from(FinancialTransaction)
        .join(debit, debit.c.transaction_id == FinancialTransaction.id)
        .join(credit, credit.c.transaction_id == FinancialTransaction.id)
        .where(*conditions)
        .subquery()
    )


def _token(
    loan: LoanAgreement, item: LoanInstallmentResponse, group: list[LoanPaymentCandidate]
) -> str:
    payload = [
        loan.id,
        loan.name,
        loan.account_id,
        loan.payment_account_id,
        loan.active_schedule_revision_id,
        item.id,
        item.number,
        item.bank_number,
        item.due_date,
        item.total_pln,
        item.remaining_pln,
        [t.model_dump(mode="json") for t in group],
    ]
    return hashlib.sha256(json.dumps(payload, default=str).encode()).hexdigest()


async def suggest_payments(
    db: AsyncSession, loan: LoanAgreement, installments: list[LoanInstallmentResponse]
) -> None:
    today = _local_today()
    windows = {}
    exact: dict[tuple[date, int], list[LoanInstallmentResponse]] = defaultdict(list)
    for item in installments:
        if item.remaining_pln <= 0:
            continue
        days = {day for day in payment_dates(item.due_date) if day <= today}
        if days:
            windows[item.id] = days
            exact[item.due_date, item.remaining_pln].append(item)
    if not windows:
        return
    transfers = eligible_transfers(loan)
    rows = await db.execute(
        select(transfers)
        .where(transfers.c.date.in_(set().union(*windows.values())))
        .order_by(transfers.c.date, transfers.c.id)
    )
    # Reserve same-day exact candidates first, including disputed ones.
    other: dict[date, list[LoanPaymentCandidate]] = defaultdict(list)
    for txn in rows:
        candidate = LoanPaymentCandidate(
            transaction_id=txn.id,
            transaction_date=txn.date,
            description=txn.description,
            amount_pln=txn.base_amount_pln,
        )
        possible = exact.get((txn.date, txn.base_amount_pln))
        if not possible:
            other[txn.date].append(candidate)
        elif not possible[0].payment_ambiguous:
            if len(possible) == 1 and not possible[0].payment_match:
                item = possible[0]
                item.payment_match = PaymentMatch(
                    transaction_id=txn.id,
                    description=txn.description,
                    token=_token(loan, item, [candidate]),
                )
            else:
                for item in possible:
                    item.payment_match = None
                    item.payment_ambiguous = True

    # Never choose a subset of a group or propose the same transfer twice.
    by_day: dict[date, list[LoanInstallmentResponse]] = defaultdict(list)
    for item in installments:
        if not item.payment_match and not item.payment_ambiguous:
            for day in windows.get(item.id, set()):
                if day in other:
                    by_day[day].append(item)
    for items in by_day.values():
        if len(items) > 1:
            for item in items:
                item.payment_ambiguous = True
    for item in installments:
        if item.payment_match or item.payment_ambiguous:
            continue
        group = [t for day in sorted(windows.get(item.id, set())) for t in other.get(day, [])]
        if not group:
            continue
        total = sum(t.amount_pln for t in group)
        if total > item.remaining_pln and len(group) > 1:
            item.payment_ambiguous = True
            continue
        item.payment_proposal = PaymentProposal(
            transfers=group,
            total_pln=total,
            token=_token(loan, item, group) if total <= item.remaining_pln else None,
        )
