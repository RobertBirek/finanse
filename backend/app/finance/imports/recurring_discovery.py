"""Find reviewable recurring expenses among the owner's posted bank imports."""

import uuid

from pydantic import BaseModel
from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.finance.imports.models import (
    ImportBankIdentity,
    ImportBatch,
    ImportEvidence,
    ImportRow,
    ImportSource,
)
from app.finance.imports.recurring_proposals import (
    RecurringProposalResponse,
    _normalized_description_expression,
    propose_recurring_expense,
)
from app.finance.models import (
    Account,
    ConditionalRecurringObligation,
    FinancialTransaction,
    Posting,
)


class DiscoveredExpense(BaseModel):
    account_id: uuid.UUID
    batch_id: uuid.UUID
    row_id: uuid.UUID
    transaction_id: uuid.UUID
    import_evidence_id: uuid.UUID
    analysis: RecurringProposalResponse


class DiscoveredExpensePage(BaseModel):
    items: list[DiscoveredExpense]
    next_offset: int | None


async def discover_recurring_expenses(
    db: AsyncSession, owner: uuid.UUID, offset: int, limit: int
) -> DiscoveredExpensePage:
    booking_date = ImportRow.fields["booking_date"].as_string()
    series = (Account.id, Posting.source_currency, _normalized_description_expression())
    other = aliased(ImportEvidence)
    ranked = (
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
    candidates = (
        await db.execute(
            select(ranked)
            .where(
                ranked.c.position == 1,
                ranked.c.observations >= 3,
                ~select(ConditionalRecurringObligation.id)
                .where(
                    ConditionalRecurringObligation.user_id == owner,
                    ConditionalRecurringObligation.import_evidence_id
                    == ranked.c.import_evidence_id,
                )
                .exists(),
            )
            .order_by(ranked.c.booking_date.desc(), ranked.c.row_id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    ).all()

    items = []
    for row in candidates[:limit]:
        analysis = await propose_recurring_expense(
            db, owner, row.batch_id, row.row_id, row.account_id
        )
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
        items=items, next_offset=offset + limit if len(candidates) > limit else None
    )
