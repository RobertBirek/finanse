"""Read-only, exact one-to-one matches. Only explicit confirmation creates a link."""

import hashlib
import json
from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import Subquery

from app.finance.allegro_pay_models import AllegroPayAllocation
from app.finance.dates import _local_today
from app.finance.loan_schemas import LoanInstallmentResponse, PaymentMatch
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


async def suggest_payments(
    db: AsyncSession, loan: LoanAgreement, installments: list[LoanInstallmentResponse]
) -> None:
    today = _local_today()
    due: dict[tuple[date, int], list[LoanInstallmentResponse]] = defaultdict(list)
    for item in installments:
        if item.remaining_pln > 0 and item.due_date <= today:
            due[item.due_date, item.remaining_pln].append(item)
    if not due:
        return
    transfers = eligible_transfers(loan)
    rows = await db.execute(
        select(transfers).where(
            transfers.c.date.in_({key[0] for key in due}),
            transfers.c.base_amount_pln.in_({key[1] for key in due}),
        )
    )
    for txn in rows:
        possible = due.get((txn.date, txn.base_amount_pln), [])
        if not possible or possible[0].payment_ambiguous:
            continue
        for item in possible:
            if len(possible) != 1 or item.payment_match:
                item.payment_match = None
                item.payment_ambiguous = True
                continue
            payload = [
                loan.id,
                loan.name,
                loan.account_id,
                loan.payment_account_id,
                loan.active_schedule_revision_id,
                item.id,
                item.number,
                item.due_date,
                item.total_pln,
                item.remaining_pln,
                txn.id,
                txn.description,
            ]
            token = hashlib.sha256(json.dumps(payload, default=str).encode()).hexdigest()
            item.payment_match = PaymentMatch(
                transaction_id=txn.id, description=txn.description, token=token
            )
