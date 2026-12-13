"""Read-only monthly payment signals. Never used to post or suppress a forecast."""

import hashlib
from collections import defaultdict
from datetime import date, timedelta
from statistics import median_low
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.dates import _add_month, _local_today
from app.finance.imports.models import ImportBatch, ImportEvidence, ImportRow, ImportSource
from app.finance.imports.recurring_detection import DAY_TOLERANCE, _merchant_key
from app.finance.imports.settlement_policy import description_key
from app.finance.models import (
    Account,
    ConditionalRecurringObligation,
    FinanceCommandReceipt,
    FinancialTransaction,
    Posting,
    ScheduledFinanceItem,
)

# Display hints only. A merchant name is never proof of a rate or invoice amount.
BILLING_HINTS = {"contabo": "EUR", "openai": "USD"}


def series_key(account_id: UUID, currency: str, merchant: str) -> str:
    return hashlib.sha256(f"{account_id}:{currency}:{_merchant_key(merchant)}".encode()).hexdigest()


class Charge(BaseModel):
    day: date
    amount: int
    statement: bool


Status = Literal["expected", "not_seen", "ambiguous"]


class SubscriptionReview(BaseModel):
    account_id: UUID
    merchant: str
    currency: str
    possible_billing_currency: str | None
    charges: list[Charge]
    expected: date
    status: Status
    schedule: str | None
    multiple_schedules: bool


def monthly_series(charges: list[Charge], today: date) -> list[tuple[list[Charge], date, Status]]:
    """Require three consecutive singleton windows; disjoint series may share a merchant."""
    result: list[tuple[list[Charge], date, Status]] = []
    used: set[date] = set()
    by_month: dict[date, list[Charge]] = defaultdict(list)
    for charge in charges:
        by_month[charge.day.replace(day=1)].append(charge)
    for anchor in sorted(charges, key=lambda x: x.day, reverse=True):
        if anchor.day in used:
            continue
        month = anchor.day.replace(day=1)
        history = []
        for offset in range(3):
            window = [
                c
                for c in by_month[_add_month(month, -offset)]
                if abs(c.day.day - anchor.day.day) <= DAY_TOLERANCE
            ]
            if len(window) != 1 or window[0].day in used:
                break
            history.append(window[0])
        if len(history) != 3 or not any(c.statement for c in history):
            continue
        day = median_low([c.day.day for c in history])
        if max(c.day.day for c in history) - min(c.day.day for c in history) > DAY_TOLERANCE:
            continue
        next_month = _add_month(month)
        expected = min(
            next_month + timedelta(days=day - 1), _add_month(next_month) - timedelta(days=1)
        )
        later = [c for c in charges if c.day > anchor.day and abs(c.day.day - day) <= DAY_TOLERANCE]
        status: Status
        if later:
            status = "ambiguous"
        elif today > expected + timedelta(days=DAY_TOLERANCE):
            status = "not_seen"
        else:
            status = "expected"
        result.append((history[::-1], expected, status))
        used.update(c.day for c in history)
    return result


async def subscription_reviews(
    db: AsyncSession, owner: UUID, today: date | None = None
) -> list[SubscriptionReview]:
    today = today or _local_today()
    # Read each debit once, even when an existing Actual transaction was linked later.
    statement = (
        select(ImportEvidence.id)
        .select_from(ImportEvidence)
        .join(ImportRow, ImportRow.id == ImportEvidence.row_id)
        .join(ImportSource, ImportSource.id == ImportRow.source_id)
        .join(ImportBatch, ImportBatch.id == ImportRow.batch_id)
        .where(
            ImportEvidence.user_id == owner,
            ImportEvidence.posting_id == Posting.id,
            ImportEvidence.transaction_id == FinancialTransaction.id,
            ImportEvidence.component.in_(("whole", "main")),
            ImportEvidence.attributed_source_amount == -Posting.source_amount,
            ImportSource.current_revision_id == ImportRow.revision_id,
            ImportSource.processing_state == "ready",
            ImportSource.validation_state == "passed",
            ImportBatch.archived_at.is_(None),
            ImportRow.kind == "statement",
            ImportRow.fields["state"].as_string() == "posted",
            ImportRow.fields["currency"].as_string() == Posting.source_currency,
        )
        .exists()
    )
    rows = await db.execute(
        select(
            Account.id,
            Posting.source_currency,
            FinancialTransaction.description,
            FinancialTransaction.date,
            Posting.source_amount,
            statement,
        )
        .select_from(FinancialTransaction)
        .join(Posting, Posting.transaction_id == FinancialTransaction.id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            FinancialTransaction.user_id == owner,
            Account.user_id == owner,
            Account.is_active.is_(True),
            Account.is_budget_account.is_(True),
            FinancialTransaction.type == "expense",
            FinancialTransaction.is_pending.is_(False),
            FinancialTransaction.date.between(_add_month(today.replace(day=1), -4), today),
            Posting.direction == "debit",
            Posting.source_amount > 0,
            Posting.source_currency == Account.currency,
        )
    )
    groups: dict[tuple[UUID, str, str], list[Charge]] = defaultdict(list)
    for account, currency, text, day, amount, linked in rows:
        key = description_key(text)
        if (
            not key
            or "revolut" in key
            or key.startswith(("zasilenie", "top up", "top-up"))
            or len(key) > 200
        ):
            continue
        groups[account, currency, key].append(Charge(day=day, amount=amount, statement=linked))

    decisions = dict(
        (
            await db.execute(
                select(FinanceCommandReceipt.key, FinanceCommandReceipt.entity_id).where(
                    FinanceCommandReceipt.user_id == owner,
                    FinanceCommandReceipt.action == "review_expense_series",
                )
            )
        )
        .tuples()
        .all()
    )
    schedules = (
        await db.scalars(
            select(ScheduledFinanceItem).where(
                ScheduledFinanceItem.user_id == owner,
                ScheduledFinanceItem.is_active.is_(True),
                ScheduledFinanceItem.type == "expense",
                ScheduledFinanceItem.cadence == "monthly",
            )
        )
    ).all()
    obligations = (
        await db.scalars(
            select(ConditionalRecurringObligation).where(
                ConditionalRecurringObligation.user_id == owner,
                ConditionalRecurringObligation.is_active.is_(True),
                ConditionalRecurringObligation.cadence == "monthly",
            )
        )
    ).all()
    reviews = []
    for (account, currency, key), charges in groups.items():
        fingerprint = series_key(account, currency, key)
        linked_id = decisions.get(fingerprint)
        if fingerprint in decisions and linked_id is None:
            continue
        for history, expected, status in monthly_series(charges, today):
            matches = [
                s.name
                for s in schedules
                if s.account_id == account
                and s.currency == currency
                and (s.id == linked_id if linked_id else description_key(s.name) == key)
                and abs(s.due_day - expected.day) <= DAY_TOLERANCE
            ]
            for obligation in obligations:
                if (
                    linked_id is not None
                    or description_key(obligation.name) != key
                    or abs(obligation.due_day - expected.day) > DAY_TOLERANCE
                ):
                    continue
                if (
                    (account, currency)
                    == (obligation.primary_account_id, obligation.primary_currency)
                    and obligation.condition_state != "not_satisfied"
                ) or (
                    (account, currency)
                    == (obligation.fallback_account_id, obligation.fallback_currency)
                    and obligation.condition_state != "satisfied"
                ):
                    matches.append(obligation.name)
            reviews.append(
                SubscriptionReview(
                    account_id=account,
                    merchant=key,
                    currency=currency,
                    possible_billing_currency=BILLING_HINTS.get(key),
                    charges=history,
                    expected=expected,
                    status=status,
                    schedule=matches[0] if len(matches) == 1 else None,
                    multiple_schedules=len(matches) > 1,
                )
            )
    return sorted(reviews, key=lambda r: (r.expected, r.merchant, str(r.account_id)))
