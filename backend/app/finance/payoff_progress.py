"""Owner-confirmed extra principal. Tracking has no effect on bookings or balances."""

from datetime import date
from hashlib import sha256
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance import loans
from app.finance.cashflow import get_planning_forecast
from app.finance.cashflow_schemas import CashflowForecastResponse
from app.finance.document_guards import lock_document_mutations
from app.finance.models import LoanAgreement, PayoffPlan, PayoffTarget
from app.finance.monthly_payoff import MonthlyPlan, MonthlyRequest, monthly_plan
from app.finance.overpayment import Amount
from app.finance.payoff_preparation import Preparation, prepare


class PlanConflict(Exception):
    pass


class SaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    scenario: MonthlyRequest
    preview_key: str = Field(pattern=r"^[a-f0-9]{64}$")


class PlanVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, gt=0)


class Confirmation(PlanVersion):
    confirmed: Amount


class Goal(BaseModel):
    id: UUID
    loan_id: UUID
    name: str
    month: date
    principal: Amount
    fee: Amount
    confirmed: Amount
    changed: bool
    status: Literal["future", "open", "partial", "missed", "done"]


class Progress(BaseModel):
    id: UUID
    start_month: date
    version: int
    archived: bool
    strategy: Literal["avalanche", "snowball"]
    planned: Amount
    credited: Amount
    goals: list[Goal]


def preview_key(data: MonthlyRequest, result: MonthlyPlan) -> str:
    payload = data.model_dump_json() + result.model_dump_json(exclude={"preview_key"})
    return sha256(payload.encode()).hexdigest()


async def preview(
    db: AsyncSession,
    owner: UUID,
    data: MonthlyRequest,
    today: date,
    forecast: CashflowForecastResponse,
) -> tuple[MonthlyPlan, Preparation | None]:
    draft = None
    if data.preparation is not None:
        draft = prepare(owner, await loans.planning_details(db, owner, today), forecast, today)
        if not draft.matches(data):
            raise PlanConflict("Dane planu uległy zmianie. Przygotuj go ponownie.")
    result = monthly_plan(data, forecast, today)
    if draft and result.payments and not result.issue:
        result.preview_key = preview_key(data, result)
    return result, draft


async def save(db: AsyncSession, owner: UUID, data: SaveRequest, today: date) -> UUID:
    await lock_document_mutations(db, owner)
    fingerprint = sha256(data.model_dump_json().encode()).hexdigest()
    prior = await db.scalar(
        select(PayoffPlan).where(
            PayoffPlan.user_id == owner, PayoffPlan.request_id == data.request_id
        )
    )
    if prior:
        if prior.fingerprint != fingerprint or prior.archived_on:
            raise PlanConflict("Podgląd został już wykorzystany.")
        return prior.id
    if await db.scalar(
        select(PayoffPlan.id).where(PayoffPlan.user_id == owner, PayoffPlan.archived_on.is_(None))
    ):
        raise PlanConflict("Masz już aktywny plan. Sprawdź jego postęp przed zapisaniem kolejnego.")
    forecast = await get_planning_forecast(db, owner, today=today)
    result, draft = await preview(db, owner, data.scenario, today, forecast)
    if not draft or result.preview_key != data.preview_key or not result.payments:
        raise PlanConflict("Przygotuj ponownie plan z nadpłatami.")
    sources = [r for r in draft.loans if r.option]
    plan = PayoffPlan(
        user_id=owner,
        request_id=data.request_id,
        fingerprint=fingerprint,
        strategy=result.choice,
        start_month=today.replace(day=1),
    )
    db.add(plan)
    await db.flush()
    for extra in result.payments:
        source = sources[extra.loan]
        db.add(
            PayoffTarget(
                user_id=owner,
                plan_id=plan.id,
                loan_id=source.id,
                revision_id=source.revision,
                month=date.fromisoformat(extra.month + "-01"),
                principal=extra.principal,
                fee=extra.fee,
            )
        )
    await db.flush()
    return plan.id


def summarize(
    plan: PayoffPlan, rows: list[tuple[PayoffTarget, LoanAgreement]], today: date
) -> Progress:
    goals = []
    current = (plan.archived_on or today).replace(day=1)
    for target, loan in rows:
        status: Literal["future", "open", "partial", "missed", "done"]
        if target.confirmed >= target.principal:
            status = "done"
        elif target.month < current:
            status = "missed"
        elif target.month > current:
            status = "future"
        else:
            status = "partial" if target.confirmed else "open"
        goals.append(
            Goal(
                id=target.id,
                loan_id=loan.id,
                name=loan.name,
                month=target.month,
                principal=target.principal,
                fee=target.fee,
                confirmed=target.confirmed,
                changed=not loan.is_active
                or target.revision_id != loan.active_schedule_revision_id,
                status=status,
            )
        )
    if plan.strategy not in ("avalanche", "snowball"):
        raise ValueError("Invalid strategy")
    return Progress(
        id=plan.id,
        start_month=plan.start_month,
        version=plan.version,
        archived=plan.archived_on is not None,
        strategy="avalanche" if plan.strategy == "avalanche" else "snowball",
        goals=goals,
        planned=sum(g.principal for g in goals),
        credited=sum(min(g.principal, g.confirmed) for g in goals),
    )


async def history(db: AsyncSession, owner: UUID, today: date) -> list[Progress]:
    rows = await db.execute(
        select(PayoffPlan, PayoffTarget, LoanAgreement)
        .select_from(PayoffPlan)
        .join(PayoffTarget, PayoffTarget.plan_id == PayoffPlan.id)
        .join(LoanAgreement, LoanAgreement.id == PayoffTarget.loan_id)
        .where(
            PayoffPlan.user_id == owner,
            PayoffTarget.user_id == owner,
            LoanAgreement.user_id == owner,
        )
        .order_by(
            PayoffPlan.archived_on.is_not(None),
            PayoffPlan.created_at.desc(),
            PayoffPlan.id,
            PayoffTarget.month,
            PayoffTarget.loan_id,
        )
    )
    groups: dict[PayoffPlan, list[tuple[PayoffTarget, LoanAgreement]]] = {}
    for plan, target, loan in rows:
        groups.setdefault(plan, []).append((target, loan))
    return [summarize(plan, items, today) for plan, items in groups.items()]


async def change(
    db: AsyncSession,
    owner: UUID,
    plan_id: UUID,
    data: PlanVersion,
    today: date,
    target_id: UUID | None = None,
) -> None:
    await lock_document_mutations(db, owner)
    plan = await db.scalar(
        select(PayoffPlan)
        .where(PayoffPlan.user_id == owner, PayoffPlan.id == plan_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not plan:
        raise LookupError
    if plan.archived_on or plan.version != data.version:
        raise PlanConflict("Plan został zmieniony. Odśwież postęp.")
    if isinstance(data, Confirmation):
        target = await db.scalar(
            select(PayoffTarget)
            .where(
                PayoffTarget.plan_id == plan.id,
                PayoffTarget.user_id == owner,
                PayoffTarget.id == target_id,
            )
            .with_for_update()
        )
        if not target:
            raise LookupError
        if target.month > today:
            raise PlanConflict("Nie możesz potwierdzić przyszłej nadpłaty.")
        target.confirmed = data.confirmed
    else:
        plan.archived_on = today
    plan.version += 1
    await db.flush()
