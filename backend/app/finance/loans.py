"""Loan schedule plans and explicit links to immutable existing transfers."""

import uuid
from datetime import date

from sqlalchemy import ARRAY, UUID, any_, case, false, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.finance.credit_card_models import CreditCard
from app.finance.dates import _local_today
from app.finance.document_guards import lock_document_mutations
from app.finance.loan_reconciliation import StalePaymentMatch, eligible_transfers, suggest_payments
from app.finance.loan_schedule_models import LoanScheduleMembership
from app.finance.loan_schedule_projection import (
    active_installment_predicate,
    assert_active_installment,
    assert_manual_schedule_mutation,
)
from app.finance.loan_schemas import (
    LoanCreate,
    LoanDetailResponse,
    LoanInstallmentCreate,
    LoanInstallmentResponse,
    LoanInstallmentUpdate,
    LoanPaymentCandidate,
    LoanPaymentCandidatesResponse,
    LoanPaymentResponse,
    LoanResponse,
    LoanUpdate,
)
from app.finance.models import (
    FinancialTransaction,
    LoanAgreement,
    LoanInstallment,
    LoanPaymentLink,
    Posting,
)
from app.finance.overpayment_options import schedule_options
from app.finance.queries import lock_accounts


def _total(row: LoanInstallment) -> int:
    return row.principal_pln + row.interest_pln + row.fees_pln


async def _owned_loan(
    db: AsyncSession, user_id: uuid.UUID, loan_id: uuid.UUID, *, lock: bool = False
) -> LoanAgreement | None:
    if lock:
        await lock_document_mutations(db, user_id)
    statement = select(LoanAgreement).where(
        LoanAgreement.id == loan_id, LoanAgreement.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return (
        await db.execute(statement.execution_options(populate_existing=True))
    ).scalar_one_or_none()


async def create_loan(db: AsyncSession, user_id: uuid.UUID, data: LoanCreate) -> LoanAgreement:
    if data.account_id == data.payment_account_id:
        raise ValueError("Loan accounts must be different")
    await lock_document_mutations(db, user_id)
    accounts = await lock_accounts(db, user_id, {data.account_id, data.payment_account_id})
    if await db.scalar(
        select(CreditCard.id)
        .where(
            CreditCard.user_id == user_id,
            CreditCard.account_id.in_({data.account_id, data.payment_account_id}),
        )
        .limit(1)
    ):
        raise ValueError("Configured card accounts cannot be used by a separate loan agreement")
    debt = accounts.get(data.account_id)
    payer = accounts.get(data.payment_account_id)
    if debt is None or payer is None:
        raise LookupError("Loan account not found")
    if (
        not debt.is_active
        or not payer.is_active
        or debt.currency != "PLN"
        or payer.currency != "PLN"
    ):
        raise ValueError("Loan accounts must be active PLN accounts")
    loan = LoanAgreement(user_id=user_id, **data.model_dump())
    db.add(loan)
    await db.flush()
    return loan


async def update_loan(
    db: AsyncSession, user_id: uuid.UUID, loan_id: uuid.UUID, data: LoanUpdate
) -> LoanAgreement | None:
    loan = await _owned_loan(db, user_id, loan_id, lock=True)
    if loan is None:
        return None
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is None:
            raise ValueError("Loan fields cannot be null")
        setattr(loan, key, value)
    await db.flush()
    return loan


async def create_loan_installment(
    db: AsyncSession, user_id: uuid.UUID, loan_id: uuid.UUID, data: LoanInstallmentCreate
) -> LoanInstallment:
    loan = await _owned_loan(db, user_id, loan_id, lock=True)
    if loan is None:
        raise LookupError("Loan not found")
    await assert_manual_schedule_mutation(db, user_id, loan.id, loan.active_schedule_revision_id)
    installment = LoanInstallment(user_id=user_id, loan_id=loan.id, **data.model_dump())
    db.add(installment)
    await db.flush()
    return installment


async def update_loan_installment(
    db: AsyncSession,
    user_id: uuid.UUID,
    loan_id: uuid.UUID,
    installment_id: uuid.UUID,
    data: LoanInstallmentUpdate,
) -> LoanInstallment | None:
    loan = await _owned_loan(db, user_id, loan_id, lock=True)
    if loan is None:
        return None
    installment = (
        await db.execute(
            select(LoanInstallment)
            .where(
                LoanInstallment.id == installment_id,
                LoanInstallment.loan_id == loan_id,
                LoanInstallment.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if installment is None:
        return None
    await assert_manual_schedule_mutation(
        db, user_id, loan.id, loan.active_schedule_revision_id, installment
    )
    linked = await db.scalar(
        select(LoanPaymentLink.id).where(LoanPaymentLink.installment_id == installment.id).limit(1)
    )
    if linked is not None:
        raise ValueError("Cannot change a linked installment")
    updates = data.model_dump(exclude_unset=True)
    if any(value is None for value in updates.values()):
        raise ValueError("Installment fields cannot be null")
    values = {
        key: updates.get(key, getattr(installment, key))
        for key in ("principal_pln", "interest_pln", "fees_pln")
    }
    total = sum(values.values())
    if total == 0 or total > 9_007_199_254_740_991:
        raise ValueError("Installment total must be between 1 and the API amount limit")
    for key, value in updates.items():
        setattr(installment, key, value)
    await db.flush()
    return installment


async def delete_loan_installment(
    db: AsyncSession, user_id: uuid.UUID, loan_id: uuid.UUID, installment_id: uuid.UUID
) -> bool:
    loan = await _owned_loan(db, user_id, loan_id, lock=True)
    if loan is None:
        return False
    installment = (
        await db.execute(
            select(LoanInstallment)
            .where(
                LoanInstallment.id == installment_id,
                LoanInstallment.loan_id == loan_id,
                LoanInstallment.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if installment is None:
        return False
    await assert_manual_schedule_mutation(
        db, user_id, loan.id, loan.active_schedule_revision_id, installment
    )
    if (
        await db.scalar(
            select(LoanPaymentLink.id)
            .where(LoanPaymentLink.installment_id == installment.id)
            .limit(1)
        )
        is not None
    ):
        raise ValueError("Cannot delete a linked installment")
    await db.delete(installment)
    await db.flush()
    return True


def _valid_transfer_amount(transaction: FinancialTransaction, loan: LoanAgreement) -> int:
    postings = transaction.postings
    if (
        transaction.user_id != loan.user_id
        or transaction.type != "transfer"
        or transaction.is_pending
        or transaction.date > _local_today()
        or len(postings) != 2
    ):
        raise ValueError("Transaction is not an eligible loan payment transfer")
    debit = next(
        (
            p
            for p in postings
            if p.account_id == loan.payment_account_id
            and p.direction == "debit"
            and p.category_id is None
        ),
        None,
    )
    credit = next(
        (
            p
            for p in postings
            if p.account_id == loan.account_id and p.direction == "credit" and p.category_id is None
        ),
        None,
    )
    if debit is None or credit is None or debit is credit:
        raise ValueError("Transaction is not an eligible loan payment transfer")
    if any(
        p.source_currency != "PLN" or p.fx_rate != 1 or p.source_amount != p.base_amount_pln
        for p in postings
    ):
        raise ValueError("Transaction is not an eligible PLN loan payment transfer")
    if debit.base_amount_pln <= 0 or debit.base_amount_pln != credit.base_amount_pln:
        raise ValueError("Transaction is not an eligible loan payment transfer")
    return debit.base_amount_pln


async def link_loan_payment(
    db: AsyncSession,
    user_id: uuid.UUID,
    loan_id: uuid.UUID,
    installment_id: uuid.UUID,
    transaction_id: uuid.UUID,
    *,
    match_token: str | None = None,
    additional_transaction_ids: tuple[uuid.UUID, ...] = (),
) -> LoanDetailResponse | None:
    loan = await _owned_loan(db, user_id, loan_id, lock=True)
    if loan is None:
        return None
    installment = (
        await db.execute(
            select(LoanInstallment)
            .where(
                LoanInstallment.id == installment_id,
                LoanInstallment.loan_id == loan.id,
                LoanInstallment.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if installment is None:
        return None
    assert_active_installment(installment)
    ids = [transaction_id, *additional_transaction_ids]
    if len(set(ids)) != len(ids) or (additional_transaction_ids and not match_token):
        raise ValueError("Invalid payment group")
    # Bind the whole group as one PostgreSQL array, including on retries.
    selected_ids = any_(literal(ids, type_=ARRAY(UUID(as_uuid=True))))
    transactions = (
        await db.scalars(
            select(FinancialTransaction)
            .where(FinancialTransaction.id == selected_ids, FinancialTransaction.user_id == user_id)
            .order_by(FinancialTransaction.id)
            .options(selectinload(FinancialTransaction.postings))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    if len(transactions) != len(ids):
        raise LookupError("Transaction not found")
    from app.finance.allegro_pay_models import AllegroPayAllocation

    if await db.scalar(
        select(AllegroPayAllocation.id)
        .where(AllegroPayAllocation.transaction_id == selected_ids)
        .limit(1)
    ):
        raise ValueError("Transaction is already linked to Allegro Pay")
    existing = (
        await db.scalars(
            select(LoanPaymentLink)
            .where(LoanPaymentLink.transaction_id == selected_ids)
            .order_by(LoanPaymentLink.transaction_id)
            .with_for_update()
        )
    ).all()
    if existing:
        if len(existing) == len(ids) and all(
            link.installment_id == installment.id for link in existing
        ):
            return await get_loan(db, user_id, loan.id)
        if match_token:
            raise StalePaymentMatch("Powiązania przelewów zmieniły się. Odśwież listę.")
        raise ValueError("Transaction is already linked to another installment")
    if match_token is not None:
        fresh = await get_loan(db, user_id, loan_id)
        item = (
            next((i for i in fresh.installments if i.id == installment_id), None) if fresh else None
        )
        match = item.payment_match if item else None
        proposal = item.payment_proposal if item else None
        if not (
            (match and match.token == match_token and [match.transaction_id] == ids)
            or (
                proposal
                and proposal.token == match_token
                and [t.transaction_id for t in proposal.transfers] == ids
            )
        ):
            raise StalePaymentMatch("Propozycja spłaty jest nieaktualna. Odśwież listę.")
    amount = sum(_valid_transfer_amount(txn, loan) for txn in transactions)
    paid = await _installment_paid(db, installment.id)
    if paid + amount > _total(installment):
        raise ValueError("Payment exceeds installment remaining amount")
    db.add_all(
        [
            LoanPaymentLink(user_id=user_id, installment_id=installment.id, transaction_id=tid)
            for tid in ids
        ]
    )
    await db.flush()
    return await get_loan(db, user_id, loan.id)


async def unlink_loan_payment(
    db: AsyncSession, user_id: uuid.UUID, loan_id: uuid.UUID, link_id: uuid.UUID
) -> bool:
    # Always take the agreement before installment/link locks, just as linking
    # does. This prevents opposite lock orders on an idempotent link vs unlink.
    if await _owned_loan(db, user_id, loan_id, lock=True) is None:
        return False
    link = (
        await db.execute(
            select(LoanPaymentLink)
            .join(LoanInstallment)
            .where(
                LoanPaymentLink.id == link_id,
                LoanPaymentLink.user_id == user_id,
                LoanInstallment.loan_id == loan_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if link is None:
        return False
    await db.delete(link)
    await db.flush()
    return True


async def _installment_paid(db: AsyncSession, installment_id: uuid.UUID) -> int:
    value = await db.scalar(
        select(func.coalesce(func.sum(Posting.base_amount_pln), 0))
        .select_from(LoanPaymentLink)
        .join(FinancialTransaction, FinancialTransaction.id == LoanPaymentLink.transaction_id)
        .join(Posting, Posting.transaction_id == FinancialTransaction.id)
        .join(LoanInstallment, LoanInstallment.id == LoanPaymentLink.installment_id)
        .join(LoanAgreement, LoanAgreement.id == LoanInstallment.loan_id)
        .where(
            LoanPaymentLink.installment_id == installment_id,
            Posting.account_id == LoanAgreement.payment_account_id,
            Posting.direction == "debit",
        )
    )
    return int(value or 0)


async def planning_details(
    db: AsyncSession, owner: uuid.UUID, today: date
) -> list[LoanDetailResponse]:
    active = (
        await db.scalars(
            select(LoanAgreement)
            .where(LoanAgreement.user_id == owner, LoanAgreement.is_active.is_(True))
            .order_by(LoanAgreement.id)
        )
    ).all()
    return [await _detail(db, loan, planning_day=today) for loan in active]


async def _detail(
    db: AsyncSession, loan: LoanAgreement, *, planning_day: date | None = None
) -> LoanDetailResponse:
    installments = list(
        (
            await db.execute(
                select(LoanInstallment)
                .where(
                    LoanInstallment.loan_id == loan.id,
                    LoanInstallment.user_id == loan.user_id,
                    active_installment_predicate(),
                )
                .order_by(LoanInstallment.due_date, LoanInstallment.number, LoanInstallment.id)
            )
        ).scalars()
    )
    links = (
        await db.execute(
            select(LoanPaymentLink, FinancialTransaction, Posting)
            .join(FinancialTransaction, FinancialTransaction.id == LoanPaymentLink.transaction_id)
            .join(Posting, Posting.transaction_id == FinancialTransaction.id)
            .where(
                LoanPaymentLink.installment_id.in_([i.id for i in installments])
                if installments
                else false(),
                LoanPaymentLink.user_id == loan.user_id,
                FinancialTransaction.user_id == loan.user_id,
                Posting.account_id == loan.payment_account_id,
                Posting.direction == "debit",
            )
            .order_by(FinancialTransaction.date, FinancialTransaction.id)
        )
    ).all()
    payment_rows: dict[uuid.UUID, list[LoanPaymentResponse]] = {
        item.id: [] for item in installments
    }
    for link, transaction, posting in links:
        payment_rows[link.installment_id].append(
            LoanPaymentResponse(
                id=link.id,
                transaction_id=transaction.id,
                transaction_date=transaction.date,
                amount_pln=posting.base_amount_pln,
            )
        )
    responses = []
    memberships = (
        (
            await db.scalars(
                select(LoanScheduleMembership).where(
                    LoanScheduleMembership.revision_id == loan.active_schedule_revision_id,
                    LoanScheduleMembership.user_id == loan.user_id,
                    LoanScheduleMembership.loan_id == loan.id,
                )
            )
        ).all()
        if loan.active_schedule_revision_id is not None
        else []
    )
    source_rows = {m.installment_id: m for m in memberships}
    for item in installments:
        total = _total(item)
        paid = sum(row.amount_pln for row in payment_rows[item.id])
        remaining = total - paid
        responses.append(
            LoanInstallmentResponse(
                id=item.id,
                number=item.number,
                due_date=item.due_date,
                principal_pln=item.principal_pln,
                interest_pln=item.interest_pln,
                fees_pln=item.fees_pln,
                total_pln=total,
                paid_pln=paid,
                remaining_pln=remaining,
                payment_status="paid" if remaining == 0 else "partial" if paid else "unpaid",
                payments=payment_rows[item.id],
                bank_number=source_rows[item.id].bank_number if item.id in source_rows else None,
                schedule_revision_id=loan.active_schedule_revision_id
                if item.id in source_rows
                else None,
            )
        )
    ledger_balance = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    case(
                        (Posting.direction == "credit", Posting.base_amount_pln),
                        else_=-Posting.base_amount_pln,
                    )
                ),
                0,
            )
        ).where(Posting.account_id == loan.account_id)
    )
    principal = sum(item.principal_pln for item in installments)
    interest = sum(item.interest_pln for item in installments)
    fees = sum(item.fees_pln for item in installments)
    paid = sum(item.paid_pln for item in responses)
    total = principal + interest + fees
    return LoanDetailResponse(
        id=loan.id,
        name=loan.name,
        account_id=loan.account_id,
        payment_account_id=loan.payment_account_id,
        is_active=loan.is_active,
        ledger_balance_pln=int(ledger_balance or 0),
        planned_principal_pln=principal,
        planned_interest_pln=interest,
        planned_fees_pln=fees,
        total_planned_pln=total,
        paid_pln=paid,
        remaining_pln=total - paid,
        installments=responses,
        overpayment_options=schedule_options(
            loan,
            responses,
            source_rows,
            planning_day or _local_today(),
            include_paid_month=planning_day is not None,
        ),
        active_schedule_revision_id=loan.active_schedule_revision_id,
    )


async def get_loan(
    db: AsyncSession, user_id: uuid.UUID, loan_id: uuid.UUID
) -> LoanDetailResponse | None:
    loan = await _owned_loan(db, user_id, loan_id)
    if loan is None:
        return None
    detail = await _detail(db, loan)
    if loan.is_active:
        await suggest_payments(db, loan, detail.installments)
    return detail


async def get_loans(db: AsyncSession, user_id: uuid.UUID) -> list[LoanResponse]:
    loans = list(
        (
            await db.execute(
                select(LoanAgreement)
                .where(LoanAgreement.user_id == user_id)
                .order_by(LoanAgreement.created_at.desc(), LoanAgreement.id.desc())
            )
        ).scalars()
    )
    details = [await _detail(db, loan) for loan in loans]
    return [LoanResponse(**detail.model_dump(exclude={"installments"})) for detail in details]


async def get_loan_payment_candidates(
    db: AsyncSession,
    user_id: uuid.UUID,
    loan_id: uuid.UUID,
    installment_id: uuid.UUID,
    limit: int,
    offset: int,
) -> LoanPaymentCandidatesResponse | None:
    loan = await _owned_loan(db, user_id, loan_id)
    installment = (
        await db.execute(
            select(LoanInstallment).where(
                LoanInstallment.id == installment_id,
                LoanInstallment.loan_id == loan_id,
                LoanInstallment.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if loan is None or installment is None:
        return None
    assert_active_installment(installment)
    remaining = _total(installment) - await _installment_paid(db, installment.id)
    candidates = eligible_transfers(loan)
    statement = select(
        candidates.c.id, candidates.c.date, candidates.c.description, candidates.c.base_amount_pln
    ).where(candidates.c.base_amount_pln <= remaining)
    total = await db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = (
        await db.execute(
            statement.order_by(
                candidates.c.date.desc(),
                candidates.c.created_at.desc(),
                candidates.c.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return LoanPaymentCandidatesResponse(
        items=[
            LoanPaymentCandidate(
                transaction_id=row[0],
                transaction_date=row[1],
                description=row[2],
                amount_pln=row[3],
            )
            for row in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
