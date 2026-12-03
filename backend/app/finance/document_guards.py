"""Guards that keep ledger rows referenced by document allocations immutable."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.models import (
    DocumentPaymentAllocation,
    FinancialTransaction,
    Posting,
    RecurringOccurrenceResolution,
)


async def lock_document_mutations(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Take the shared owner allocation lock before taking ledger row locks."""
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtext(f"bill-allocation:{user_id}")))
    )


async def guard_allocated_transaction_change(
    db: AsyncSession, user_id: uuid.UUID, transaction_id: uuid.UUID, changes: dict[str, object]
) -> None:
    """Reject identity changes to a transaction whose posting is allocated to a bill."""
    # Narrative edits do not alter the allocated payment's identity.
    if not changes or set(changes) <= {"description"}:
        return
    resolved = await db.scalar(select(RecurringOccurrenceResolution.id).where(
        RecurringOccurrenceResolution.user_id == user_id,
        RecurringOccurrenceResolution.transaction_id == transaction_id,
    ).limit(1))
    if resolved is not None:
        raise ValueError("Cofnij powiązanie z harmonogramem przed zmianą transakcji")
    from app.finance.imports.models import ImportEvidence

    evidence = await db.scalar(
        select(ImportEvidence.id)
        .where(ImportEvidence.user_id == user_id, ImportEvidence.transaction_id == transaction_id)
        .limit(1)
    )
    if evidence is not None:
        raise ValueError("Bank import source evidence protects this payment identity")
    transaction = await db.scalar(
        select(FinancialTransaction).where(
            FinancialTransaction.id == transaction_id, FinancialTransaction.user_id == user_id
        )
    )
    if transaction is None:
        return
    identity_change = "delete" in changes or any(
        key not in {"description", "transaction_date", "is_pending"}
        or (key == "transaction_date" and value != transaction.date)
        or (key == "is_pending" and value != transaction.is_pending)
        for key, value in changes.items()
    )
    if not identity_change:
        return
    from app.finance.allegro_pay_models import AllegroPayAllocation, AllegroPayPurchase

    purchase = await db.scalar(
        select(AllegroPayPurchase.id)
        .where(
            AllegroPayPurchase.user_id == user_id,
            AllegroPayPurchase.transaction_id == transaction_id,
        )
        .limit(1)
    )
    payment = await db.scalar(
        select(AllegroPayAllocation.id)
        .where(
            AllegroPayAllocation.user_id == user_id,
            AllegroPayAllocation.transaction_id == transaction_id,
        )
        .limit(1)
    )
    if purchase is not None or payment is not None:
        raise ValueError("Transakcja jest powiązana z Allegro Pay")
    allocated = await db.scalar(
        select(DocumentPaymentAllocation.id)
        .join(Posting, Posting.id == DocumentPaymentAllocation.posting_id)
        .join(FinancialTransaction, FinancialTransaction.id == Posting.transaction_id)
        .where(FinancialTransaction.id == transaction_id, FinancialTransaction.user_id == user_id)
        .limit(1)
    )
    if allocated is not None:
        raise ValueError("Cannot change or delete a transaction linked to a document payment")


async def guard_bill_account_change(
    db: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID, changes: dict[str, object]
) -> None:
    """Prevent changing/deleting accounts referenced by a financial document."""
    from app.finance.models import FinancialDocument

    if not changes:
        return
    from app.finance.allegro_pay_models import AllegroPayProfile

    profile = await db.scalar(
        select(AllegroPayProfile.id)
        .where(AllegroPayProfile.user_id == user_id, AllegroPayProfile.account_id == account_id)
        .limit(1)
    )
    if profile is not None:
        raise ValueError("Konto jest powiązane z Allegro Pay")
    referenced = await db.scalar(
        select(FinancialDocument.id)
        .where(
            FinancialDocument.user_id == user_id, FinancialDocument.payment_account_id == account_id
        )
        .limit(1)
    )
    if referenced is not None:
        raise ValueError("Account is referenced by a financial document")


async def guard_bill_category_change(
    db: AsyncSession, user_id: uuid.UUID, category_id: uuid.UUID, changes: dict[str, object]
) -> None:
    """Prevent changing/deleting categories referenced by a financial document."""
    from app.finance.models import FinancialDocument

    if not changes:
        return
    referenced = await db.scalar(
        select(FinancialDocument.id)
        .where(FinancialDocument.user_id == user_id, FinancialDocument.category_id == category_id)
        .limit(1)
    )
    if referenced is not None:
        raise ValueError("Category is referenced by a financial document")
