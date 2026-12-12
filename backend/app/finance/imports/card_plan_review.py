"""Resolve statement observations against a saved card plan without ledger postings."""

import re
import uuid
from datetime import date

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import log_event
from app.finance.credit_card_models import CardPlan, CreditCard
from app.finance.document_guards import lock_document_mutations
from app.finance.imports.auto_policy import normalized_label
from app.finance.imports.contracts import ParsedStatement, StatementRow
from app.finance.imports.decisions import load_batch
from app.finance.imports.errors import ImportError
from app.finance.imports.models import (
    ImportDecision,
    ImportEvidence,
    ImportGroup,
    ImportGroupRow,
    ImportRow,
)
from app.finance.imports.queries import get_batch
from app.finance.imports.schemas import BatchDTO
from app.finance.imports.velo_card_breakdown import _charge, velo_card_breakdown
from app.finance.models import FinancialTransaction, Posting


class PlanTarget(BaseModel):
    id: uuid.UUID
    name: str


class PlanSelection(BaseModel):
    row_id: uuid.UUID
    plan_id: uuid.UUID
    account_id: uuid.UUID
    expected_version: int


def observation_dates(parsed: ParsedStatement) -> dict[str, date]:
    breakdown = velo_card_breakdown(parsed.model_dump(mode="json"))
    if (
        not breakdown
        or not breakdown.komfort_installment
        or not breakdown.installment_original_principal_pln
    ):
        return {}
    activations = [
        r for r in parsed.rows if _activation(r, breakdown.installment_original_principal_pln)
    ]
    if len(activations) != 1 or activations[0].booking_date is None:
        return {}
    activation = activations[0]
    day = activations[0].booking_date
    result = {activation.key: day}
    for row in parsed.rows:
        charge = _charge(row)
        if charge and charge.kind == "principal" and charge.booking_date >= day:
            result[row.key] = day
    return result


def _activation(row: StatementRow, principal: int) -> bool:
    label, _, detail = row.description.partition("\n")
    return (
        row.state == "posted"
        and row.currency == "PLN"
        and row.fee == 0
        and row.amount == principal
        and normalized_label(label) == "plan spłat ratalnych „komfort”"
        and re.fullmatch(
            r"(?:na kwotę [0-9 ]+,[0-9]{2} pln - )?uruchomienie planu ratalnego",
            normalized_label(detail),
        )
        is not None
    )


async def statement_plan_targets(
    db: AsyncSession,
    owner: uuid.UUID,
    account_id: uuid.UUID,
    source_id: uuid.UUID,
    revision_id: uuid.UUID,
    parsed: ParsedStatement,
) -> dict[str, PlanTarget]:
    dates = observation_dates(parsed)
    if not dates:
        return {}
    activation = next(r for r in parsed.rows if r.key in dates and r.amount > 0)
    # Require the matching card debit to have already been reconciled to this statement.
    plans = (
        await db.scalars(
            select(CardPlan)
            .join(CreditCard, CreditCard.id == CardPlan.card_id)
            .join(FinancialTransaction, FinancialTransaction.id == CardPlan.source_transaction_id)
            .join(ImportEvidence, ImportEvidence.transaction_id == FinancialTransaction.id)
            .join(Posting, Posting.id == ImportEvidence.posting_id)
            .join(ImportRow, ImportRow.id == ImportEvidence.row_id)
            .where(
                CardPlan.user_id == owner,
                CreditCard.user_id == owner,
                CreditCard.account_id == account_id,
                FinancialTransaction.user_id == owner,
                FinancialTransaction.type == "transfer",
                FinancialTransaction.is_pending.is_(False),
                FinancialTransaction.date == activation.booking_date,
                CardPlan.principal_pln == activation.amount,
                Posting.account_id == account_id,
                Posting.transaction_id == FinancialTransaction.id,
                Posting.direction == "debit",
                Posting.source_currency == "PLN",
                Posting.source_amount == activation.amount,
                ImportEvidence.user_id == owner,
                ImportEvidence.attributed_source_amount == -activation.amount,
                ImportRow.source_id == source_id,
                ImportRow.revision_id == revision_id,
            )
            .distinct()
        )
    ).all()
    if len(plans) != 1:
        return {}
    plan = PlanTarget(id=plans[0].id, name=plans[0].name)
    return dict.fromkeys(dates, plan)


async def confirm_plan_observation(
    db: AsyncSession, owner: uuid.UUID, batch_id: uuid.UUID, data: PlanSelection
) -> BatchDTO:
    from app.finance.imports.settlement import settlement_preview

    await lock_document_mutations(db, owner)
    batch = await load_batch(db, owner, batch_id, locked=True)
    view = await settlement_preview(db, owner, batch_id, data.account_id)
    row = next((r for r in view.rows if r.id == data.row_id), None)
    if not row or not row.plan or row.plan.id != data.plan_id:
        raise ImportError("plan_target_changed", "Odśwież wyciąg i sprawdź plan karty.", 409)
    if row.reason != "card_plan_confirmed":
        if batch.version != data.expected_version or row.reason != "card_plan_observation":
            raise ImportError("settlement_stale", "Odśwież rozliczenie wyciągu.", 409)
        group = ImportGroup(user_id=owner, batch_id=batch_id, state="committed", version=1)
        db.add(group)
        await db.flush([group])
        decision = {
            "action": "card_plan",
            "plan_id": str(row.plan.id),
            "plan_name": row.plan.name,
            "account_id": str(data.account_id),
            "row_ids": [str(row.id)],
            "group_id": str(group.id),
        }
        db.add(
            ImportDecision(
                user_id=owner, batch_id=batch_id, group_id=group.id, version=1, data=decision
            )
        )
        db.add(ImportGroupRow(user_id=owner, batch_id=batch_id, group_id=group.id, row_id=row.id))
        batch.version += 1
        await log_event(
            db,
            owner,
            "bank_import_batch",
            str(batch_id),
            "link_card_plan_observation",
            new_state=decision,
        )
        await db.flush()
    dto = await get_batch(db, owner, batch_id)
    assert dto is not None
    dto.commit_state = "partial" if dto.unresolved_count else "committed"
    batch.commit_state = dto.commit_state
    return dto
