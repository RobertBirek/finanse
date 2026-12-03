"""Explicit, reversible decisions for ambiguous scheduled occurrences."""

import uuid
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import log_event
from app.finance.cashflow import SCHEDULE_CONFIRM_ACTION, _matching_actuals, get_cashflow_forecast
from app.finance.document_guards import lock_document_mutations
from app.finance.models import (
    FinanceCommandReceipt,
    FinanceSettings,
    RecurringOccurrenceCoverage,
    RecurringOccurrenceResolution,
    ScheduledFinanceItem,
)


class ResolutionInput(BaseModel):
    decision: Literal["linked", "not_performed"]
    transaction_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_decision(self) -> "ResolutionInput":
        if (self.decision == "linked") != (self.transaction_id is not None):
            raise ValueError("Wybierz transakcję dla powiązania.")
        return self


class ResolutionCandidate(BaseModel):
    transaction_id: uuid.UUID
    date: date
    description: str
    amount_pln: int


class ResolutionView(BaseModel):
    occurrence_date: date
    decision: Literal["linked", "not_performed"]
    transaction_id: uuid.UUID | None

    model_config = {"from_attributes": True}


async def list_resolutions(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID
) -> list[RecurringOccurrenceResolution]:
    if not await db.scalar(
        select(ScheduledFinanceItem.id).where(
            ScheduledFinanceItem.id == item_id, ScheduledFinanceItem.user_id == user_id
        )
    ):
        raise LookupError("Nie znaleziono harmonogramu.")
    return list(
        (
            await db.scalars(
                select(RecurringOccurrenceResolution)
                .where(
                    RecurringOccurrenceResolution.user_id == user_id,
                    RecurringOccurrenceResolution.scheduled_item_id == item_id,
                )
                .order_by(RecurringOccurrenceResolution.occurrence_date.desc())
            )
        ).all()
    )


async def _context(db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID, due: date):
    item = await db.scalar(
        select(ScheduledFinanceItem).where(
            ScheduledFinanceItem.id == item_id,
            ScheduledFinanceItem.user_id == user_id,
            ScheduledFinanceItem.is_active.is_(True),
        )
    )
    if item is None:
        raise LookupError("Nie znaleziono harmonogramu.")
    forecast = await get_cashflow_forecast(db, user_id)
    suggestion = next(
        (s for s in forecast.suggestions if s.scheduled_item_id == item_id and s.due_date == due),
        None,
    )
    if suggestion is None or suggestion.status not in {"match_uncertain", "overdue_uncertain"}:
        raise ValueError("Pozycja zmieniła się. Odśwież prognozę.")
    return item, suggestion


async def _candidates(
    db: AsyncSession, user_id: uuid.UUID, item: ScheduledFinanceItem, due: date, amount: int | None
) -> list[ResolutionCandidate]:
    if amount is None:
        return []
    settings = await db.scalar(select(FinanceSettings).where(FinanceSettings.user_id == user_id))
    grace = timedelta(days=settings.overdue_grace_days if settings else 3)
    reserved = set(
        await db.scalars(
            select(RecurringOccurrenceResolution.transaction_id).where(
                RecurringOccurrenceResolution.user_id == user_id,
                RecurringOccurrenceResolution.transaction_id.is_not(None),
            )
        )
    )
    reserved.update(
        await db.scalars(
            select(FinanceCommandReceipt.entity_id).where(
                FinanceCommandReceipt.user_id == user_id,
                FinanceCommandReceipt.action == SCHEDULE_CONFIRM_ACTION,
                FinanceCommandReceipt.entity_id.is_not(None),
            )
        )
    )
    actuals = await _matching_actuals(db, user_id, item, start=due - grace, end=due + grace)
    candidates = {}
    for transaction, actual_amount in actuals:
        if (
            transaction.id not in reserved
            and actual_amount == amount
            and not transaction.is_pending
        ):
            candidates[transaction.id] = ResolutionCandidate(
                transaction_id=transaction.id,
                date=transaction.date,
                description=transaction.description,
                amount_pln=actual_amount,
            )
    return list(candidates.values())


async def candidates_for_occurrence(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID, due: date
) -> list[ResolutionCandidate]:
    item, suggestion = await _context(db, user_id, item_id, due)
    return await _candidates(db, user_id, item, due, suggestion.amount_pln)


async def resolve_occurrence(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID, due: date, data: ResolutionInput
) -> None:
    await lock_document_mutations(db, user_id)
    existing = await db.scalar(
        select(RecurringOccurrenceResolution)
        .where(
            RecurringOccurrenceResolution.user_id == user_id,
            RecurringOccurrenceResolution.scheduled_item_id == item_id,
            RecurringOccurrenceResolution.occurrence_date == due,
        )
        .with_for_update()
    )
    if existing is not None:
        if existing.decision == data.decision and existing.transaction_id == data.transaction_id:
            return
        raise ValueError("Najpierw cofnij poprzednią decyzję.")
    item, suggestion = await _context(db, user_id, item_id, due)
    covered = await db.scalar(
        select(RecurringOccurrenceCoverage.id).where(
            RecurringOccurrenceCoverage.user_id == user_id,
            RecurringOccurrenceCoverage.scheduled_item_id == item_id,
            RecurringOccurrenceCoverage.occurrence_date == due,
        )
    )
    if covered:
        raise ValueError("Termin jest powiązany z dokumentem.")
    if data.decision == "linked":
        candidates = await _candidates(db, user_id, item, due, suggestion.amount_pln)
        if data.transaction_id not in {candidate.transaction_id for candidate in candidates}:
            raise ValueError("Transakcja nie jest już dostępna do powiązania.")
    db.add(
        RecurringOccurrenceResolution(
            user_id=user_id,
            scheduled_item_id=item_id,
            occurrence_date=due,
            decision=data.decision,
            transaction_id=data.transaction_id,
        )
    )
    await log_event(
        db,
        user_id,
        "recurring_occurrence",
        f"{item_id}:{due}",
        "resolve",
        new_state={
            "decision": data.decision,
            "transaction_id": str(data.transaction_id) if data.transaction_id else None,
        },
    )
    await db.flush()


async def clear_resolution(
    db: AsyncSession, user_id: uuid.UUID, item_id: uuid.UUID, due: date
) -> bool:
    await lock_document_mutations(db, user_id)
    existing = await db.scalar(
        select(RecurringOccurrenceResolution)
        .where(
            RecurringOccurrenceResolution.user_id == user_id,
            RecurringOccurrenceResolution.scheduled_item_id == item_id,
            RecurringOccurrenceResolution.occurrence_date == due,
        )
        .with_for_update()
    )
    if existing is None:
        return False
    await log_event(
        db,
        user_id,
        "recurring_occurrence",
        f"{item_id}:{due}",
        "clear_resolution",
        old_state={
            "decision": existing.decision,
            "transaction_id": str(existing.transaction_id) if existing.transaction_id else None,
        },
    )
    await db.delete(existing)
    await db.flush()
    return True
