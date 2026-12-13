"""Find reviewable recurring expenses among the owner's posted bank imports."""

import hashlib
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.selectable import Subquery

from app.finance.cashflow import create_scheduled_item
from app.finance.document_guards import lock_document_mutations
from app.finance.imports.errors import ImportError
from app.finance.imports.models import (
    ImportBankIdentity,
    ImportBatch,
    ImportEvidence,
    ImportRow,
    ImportSource,
)
from app.finance.imports.recurring_detection import NewScheduleProposal
from app.finance.imports.recurring_proposals import (
    RecurringProposalResponse,
    _normalized_description_expression,
    propose_recurring_expense,
)
from app.finance.imports.subscription_review import (
    SubscriptionReview,
    series_key,
    subscription_reviews,
)
from app.finance.models import (
    Account,
    ConditionalRecurringObligation,
    FinanceCommandReceipt,
    FinancialTransaction,
    Posting,
    ScheduledFinanceItem,
)
from app.finance.schemas import ScheduledFinanceItemCreate


class DiscoveredExpense(BaseModel):
    account_id: uuid.UUID
    batch_id: uuid.UUID
    row_id: uuid.UUID
    transaction_id: uuid.UUID
    import_evidence_id: uuid.UUID
    analysis: RecurringProposalResponse


class DiscoveredExpensePage(BaseModel):
    subscriptions: list[SubscriptionReview]
    items: list[DiscoveredExpense]
    next_offset: int | None


def _ranked_series(owner: uuid.UUID) -> Subquery:
    booking_date = ImportRow.fields["booking_date"].as_string()
    series = (Account.id, Posting.source_currency, _normalized_description_expression())
    other = aliased(ImportEvidence)
    return (
        select(
            Account.id.label("account_id"),
            ImportRow.batch_id,
            ImportRow.id.label("row_id"),
            ImportEvidence.transaction_id,
            ImportEvidence.id.label("import_evidence_id"),
            booking_date.label("booking_date"),
            func.count().over(partition_by=series).label("observations"),
            func.row_number()
            .over(partition_by=series, order_by=(booking_date.desc(), ImportRow.id.desc()))
            .label("position"),
        )
        .select_from(ImportEvidence)
        .join(ImportRow, ImportRow.id == ImportEvidence.row_id)
        .join(ImportBatch, ImportBatch.id == ImportRow.batch_id)
        .join(ImportSource, ImportSource.id == ImportRow.source_id)
        .join(FinancialTransaction, FinancialTransaction.id == ImportEvidence.transaction_id)
        .join(Posting, Posting.id == ImportEvidence.posting_id)
        .join(Account, Account.id == Posting.account_id)
        .join(
            ImportBankIdentity,
            (ImportBankIdentity.group_id == ImportEvidence.group_id)
            & (ImportBankIdentity.user_id == owner)
            & (ImportBankIdentity.account_id == Account.id)
            & (ImportBankIdentity.bank == ImportSource.bank)
            & (ImportBankIdentity.currency == Posting.source_currency)
            & (
                ImportBankIdentity.strong_reference
                == ImportRow.fields["bank_reference"].as_string()
            ),
        )
        .where(
            ImportEvidence.user_id == owner,
            ImportEvidence.component.in_(("whole", "main")),
            ImportEvidence.attributed_source_amount == -Posting.source_amount,
            ImportRow.fields["amount"].as_string()
            == cast(ImportEvidence.attributed_source_amount, String),
            ImportRow.fields["currency"].as_string() == Posting.source_currency,
            ImportRow.fields["fee"].as_string() == "0",
            ImportRow.fields["state"].as_string() == "posted",
            ImportRow.kind == "statement",
            booking_date.is_not(None),
            ImportBatch.archived_at.is_(None),
            ImportSource.current_revision_id == ImportRow.revision_id,
            ImportSource.processing_state == "ready",
            ImportSource.validation_state == "passed",
            FinancialTransaction.user_id == owner,
            FinancialTransaction.type == "expense",
            FinancialTransaction.source == "bank_import",
            FinancialTransaction.is_pending.is_(False),
            Posting.transaction_id == FinancialTransaction.id,
            Posting.direction == "debit",
            Account.user_id == owner,
            Account.is_active.is_(True),
            Account.is_budget_account.is_(True),
            ~select(other.id)
            .where(
                other.user_id == owner,
                other.transaction_id == ImportEvidence.transaction_id,
                other.id != ImportEvidence.id,
            )
            .exists(),
        )
        .subquery()
    )


def _eligible(owner: uuid.UUID) -> Subquery:
    ranked = _ranked_series(owner)
    return (
        select(ranked)
        .where(
            ranked.c.position == 1,
            ranked.c.observations >= 3,
            ~select(ConditionalRecurringObligation.id)
            .where(
                ConditionalRecurringObligation.user_id == owner,
                ConditionalRecurringObligation.import_evidence_id == ranked.c.import_evidence_id,
            )
            .exists(),
        )
        .subquery()
    )


async def discover_recurring_expenses(
    db: AsyncSession, owner: uuid.UUID, offset: int, limit: int
) -> DiscoveredExpensePage:
    ranked = _eligible(owner)
    candidates = (
        await db.execute(
            select(ranked)
            .order_by(ranked.c.booking_date.desc(), ranked.c.row_id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    ).all()

    items = []
    for row in candidates[:limit]:
        analysis = await propose_recurring_expense(
            db, owner, row.batch_id, row.row_id, row.account_id, compare=True
        )
        if analysis.proposal and await _receipt(db, owner, row.account_id, analysis.proposal):
            continue
        if analysis.status == "proposed":
            items.append(
                DiscoveredExpense(
                    account_id=row.account_id,
                    batch_id=row.batch_id,
                    row_id=row.row_id,
                    transaction_id=row.transaction_id,
                    import_evidence_id=row.import_evidence_id,
                    analysis=analysis,
                )
            )
    # Advance over examined series, including those rejected by the full detector.
    return DiscoveredExpensePage(
        subscriptions=await subscription_reviews(db, owner) if offset == 0 else [],
        items=items,
        next_offset=offset + limit if len(candidates) > limit else None,
    )


class SeriesDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["manual", "link", "create"]
    schedule_id: uuid.UUID | None = None
    schedule: ScheduledFinanceItemCreate | None = None


def _key(account_id: uuid.UUID, proposal: NewScheduleProposal) -> str:
    return series_key(account_id, proposal.currency, proposal.merchant)


async def _receipt(
    db: AsyncSession, owner: uuid.UUID, account_id: uuid.UUID, proposal: NewScheduleProposal
) -> FinanceCommandReceipt | None:
    return await db.scalar(
        select(FinanceCommandReceipt).where(
            FinanceCommandReceipt.user_id == owner,
            FinanceCommandReceipt.action == "review_expense_series",
            FinanceCommandReceipt.key == _key(account_id, proposal),
        )
    )


async def decide_series(
    db: AsyncSession, owner: uuid.UUID, evidence_id: uuid.UUID, data: SeriesDecision
) -> dict:
    await lock_document_mutations(db, owner)
    ranked = _eligible(owner)
    row = (
        await db.execute(select(ranked).where(ranked.c.import_evidence_id == evidence_id))
    ).one_or_none()
    if row is None:
        raise ImportError("series_changed", "Odśwież propozycje.", 409)
    analysis = await propose_recurring_expense(
        db, owner, row.batch_id, row.row_id, row.account_id, compare=True
    )
    proposal = analysis.proposal
    if not proposal or proposal.currency != "PLN":
        raise ImportError("series_changed", "Odśwież propozycje.", 409)
    fingerprint = hashlib.sha256(data.model_dump_json().encode()).hexdigest()
    receipt = await _receipt(db, owner, row.account_id, proposal)
    if receipt:
        if receipt.request_hash != fingerprint:
            raise ImportError("series_decided", "Ta seria ma już zapisaną decyzję.", 409)
        return receipt.response_json
    if (data.schedule_id is not None) != (data.action == "link") or (data.schedule is not None) != (
        data.action == "create"
    ):
        raise ValueError("Niepoprawne parametry decyzji.")
    schedule_id = data.schedule_id
    if schedule_id:
        item = await db.scalar(
            select(ScheduledFinanceItem)
            .where(
                ScheduledFinanceItem.id == schedule_id,
                ScheduledFinanceItem.user_id == owner,
                ScheduledFinanceItem.account_id == row.account_id,
                ScheduledFinanceItem.currency == proposal.currency,
                ScheduledFinanceItem.is_active.is_(True),
                ScheduledFinanceItem.type == "expense",
            )
            .with_for_update()
        )
        if item is None:
            raise ImportError(
                "schedule_changed", "Wybierz aktywny harmonogram dla tego rachunku.", 409
            )
    if data.schedule:
        if (
            data.schedule.account_id != row.account_id
            or data.schedule.currency != proposal.currency
            or data.schedule.type != "expense"
        ):
            raise ValueError(
                "Harmonogram musi dotyczyć tego samego rachunku, waluty i rodzaju operacji."
            )
        schedule_id = (await create_scheduled_item(db, owner, data.schedule)).id
    response = {"action": data.action, "schedule_id": str(schedule_id) if schedule_id else None}
    db.add(
        FinanceCommandReceipt(
            user_id=owner,
            action="review_expense_series",
            key=_key(row.account_id, proposal),
            request_hash=fingerprint,
            entity_id=schedule_id,
            response_json=response,
        )
    )
    await db.flush()
    return response
