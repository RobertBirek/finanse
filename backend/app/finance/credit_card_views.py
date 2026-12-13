"""Batch card detail reads for plans and statements already scoped to one owned card."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.credit_card_models import (
    CardAllocation,
    CardInstallment,
    CardPlan,
    CardStatement,
    CreditCard,
)
from app.finance.models import FinancialTransaction, Posting


def _fields(item: Any) -> dict[str, Any]:
    result = {
        column.key: getattr(item, column.key)
        for column in item.__table__.columns
        if column.key
        not in {"request_payload", "user_id", "created_at", "updated_at", "request_id"}
    }
    if "apr" in result:
        result["apr"] = format(result["apr"], ".4f")
    return result


def _plan(plan: CardPlan, rows: list[CardInstallment], paid: int) -> dict:
    return {
        **_fields(plan),
        "remaining_principal_pln": plan.principal_pln - paid,
        "status": "closed" if paid == plan.principal_pln else "active",
        "installments": [
            {
                key: getattr(row, key)
                for key in ("number", "due_date", "principal_pln", "interest_pln", "fees_pln")
            }
            for row in rows
        ],
    }


def _statement(item: CardStatement, paid: int, timely: int, balance: int) -> dict:
    return {
        **_fields(item),
        "remaining_pln": max(0, item.debt_pln - paid),
        "minimum_remaining_pln": max(0, item.minimum_pln - paid),
        "paid_by_due_pln": timely,
        "reconciliation_difference_pln": max(0, -balance) - item.debt_pln,
    }


async def plan_views(db: AsyncSession, plans: Sequence[CardPlan]) -> list[dict]:
    if not plans:
        return []
    ids = [plan.id for plan in plans]
    rows: dict[uuid.UUID, list[CardInstallment]] = defaultdict(list)
    for row in await db.scalars(
        select(CardInstallment)
        .where(CardInstallment.plan_id.in_(ids))
        .order_by(CardInstallment.plan_id, CardInstallment.number)
    ):
        rows[row.plan_id].append(row)
    totals = await db.execute(
        select(CardAllocation.plan_id, func.sum(CardAllocation.principal_pln))
        .where(CardAllocation.plan_id.in_(ids))
        .group_by(CardAllocation.plan_id)
    )
    paid = {key: int(amount) for key, amount in totals}
    return [_plan(plan, rows[plan.id], paid.get(plan.id, 0)) for plan in plans]


async def statement_views(
    db: AsyncSession, card: CreditCard, statements: Sequence[CardStatement]
) -> list[dict]:
    if not statements:
        return []
    payments = await db.execute(
        select(
            CardAllocation.statement_id,
            func.sum(CardAllocation.amount_pln),
            func.sum(CardAllocation.amount_pln).filter(
                FinancialTransaction.date <= CardStatement.due_date
            ),
        )
        .join(CardStatement, CardStatement.id == CardAllocation.statement_id)
        .join(FinancialTransaction, FinancialTransaction.id == CardAllocation.transaction_id)
        .where(CardAllocation.statement_id.in_([item.id for item in statements]))
        .group_by(CardAllocation.statement_id)
    )
    paid = {key: (int(total), int(timely or 0)) for key, total, timely in payments}
    # Each posted movement contributes to all later closing balances.
    closing_dates = sorted({item.period_end for item in statements})
    movements = await db.execute(
        select(
            FinancialTransaction.date,
            func.sum(
                case(
                    (Posting.direction == "credit", Posting.source_amount),
                    else_=-Posting.source_amount,
                )
            ),
        )
        .select_from(Posting)
        .join(FinancialTransaction, FinancialTransaction.id == Posting.transaction_id)
        .where(
            FinancialTransaction.user_id == card.user_id,
            Posting.account_id == card.account_id,
            FinancialTransaction.is_pending.is_(False),
            FinancialTransaction.date <= closing_dates[-1],
        )
        .group_by(FinancialTransaction.date)
        .order_by(FinancialTransaction.date)
    )
    by_day = iter(movements)
    current = next(by_day, None)
    balances: dict[date, int] = {}
    balance = 0
    for closing in closing_dates:
        while current is not None and current[0] <= closing:
            balance += int(current[1])
            current = next(by_day, None)
        balances[closing] = balance
    return [
        _statement(item, *paid.get(item.id, (0, 0)), balances[item.period_end])
        for item in statements
    ]
