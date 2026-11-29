"""Read-only support for recurring records introduced after this application release."""

from collections.abc import Iterable
from datetime import date, timedelta
from typing import Literal

from app.finance.models import ConditionalRecurringObligation, ScheduledFinanceItem
from app.finance.schemas import CashflowSuggestion


def legacy_monthly_items[T](items: Iterable[T]) -> list[T]:
    """Keep old schedule endpoints from showing or treating annual rows as monthly."""
    return [item for item in items if getattr(item, "cadence", None) == "monthly"]


def annual_schedule_occurrences(
    item: ScheduledFinanceItem, *, start: date, end: date
) -> list[date]:
    """Return an annual anchor only; never reinterpret it as a monthly schedule."""
    if item.cadence != "annual" or item.due_month is None:
        return []
    return [
        date(year, item.due_month, item.due_day)
        for year in range(start.year, end.year + 1)
        if start <= date(year, item.due_month, item.due_day) <= end
    ]


def annual_schedule_exclusion(
    item: ScheduledFinanceItem, due_date: date, *, covered: bool
) -> CashflowSuggestion:
    """Expose an annual row without permitting the old runtime to value or confirm it."""
    reason = (
        "annual_schedule_covered_by_financial_document_legacy_read_only"
        if covered
        else "annual_schedule_legacy_read_only"
    )
    return CashflowSuggestion(
        source="annual_scheduled_item",
        source_key=f"annual-scheduled:{item.id}:{due_date.isoformat()}",
        annual_scheduled_item_id=item.id,
        name=item.name,
        type="expense" if item.type == "expense" else "income",
        due_date=due_date,
        amount_minor=None,
        currency=item.currency,
        amount_pln=None,
        status="annual_schedule_legacy_read_only",
        included_in_forecast=False,
        exclusion_reasons=[reason],
    )


def conditional_occurrences(
    obligation: ConditionalRecurringObligation, *, start: date, end: date
) -> list[date]:
    """Return dates only; this compatibility layer never values the obligation."""
    cadence = obligation.cadence
    due_month = obligation.due_month
    due_day = obligation.due_day
    if cadence == "annual":
        if due_month is None:
            return []
        return [
            date(year, due_month, due_day)
            for year in range(start.year, end.year + 1)
            if start <= date(year, due_month, due_day) <= end
        ]
    result = []
    month = start.replace(day=1)
    while month <= end:
        due = month.replace(day=due_day)
        if start <= due <= end:
            result.append(due)
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return result


def conditional_exclusion(
    obligation: ConditionalRecurringObligation, due_date: date
) -> CashflowSuggestion:
    """Make an unresolved declaration visible without inventing a PLN cash amount."""
    condition_state = obligation.condition_state
    if condition_state == "unknown":
        reason = "conditional_obligation_unresolved"
        amount_minor = None
        currency = obligation.primary_currency
        status: Literal[
            "condition_unresolved",
            "fallback_amount_unknown",
            "native_currency_forecast_unsupported",
        ] = "condition_unresolved"
    else:
        variant = "primary" if condition_state == "satisfied" else "fallback"
        amount_minor = (
            obligation.primary_amount_minor
            if variant == "primary"
            else obligation.fallback_amount_minor
        )
        currency = (
            obligation.primary_currency if variant == "primary" else obligation.fallback_currency
        )
        if amount_minor is None:
            reason = "conditional_obligation_fallback_amount_unknown"
            status = "fallback_amount_unknown"
        else:
            reason = "conditional_obligation_native_currency_unresolved"
            status = "native_currency_forecast_unsupported"
    return CashflowSuggestion(
        source="conditional_recurring_obligation",
        source_key=f"conditional-recurring:{obligation.id}:{due_date.isoformat()}",
        conditional_recurring_obligation_id=obligation.id,
        name=obligation.name,
        type="expense",
        due_date=due_date,
        amount_minor=amount_minor,
        currency=currency,
        amount_pln=None,
        status=status,
        included_in_forecast=False,
        exclusion_reasons=[reason],
    )
