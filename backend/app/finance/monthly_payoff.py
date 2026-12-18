"""Bound optional payments by the owner's projected daily balances."""

from calendar import monthrange
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field, StrictBool, field_validator

from app.finance.cashflow_projection import COMPARISON_WINDOWS
from app.finance.cashflow_schemas import CashflowForecastResponse
from app.finance.overpayment import Amount
from app.finance.repayment_strategy import (
    Completed,
    Extra,
    ExtraWindow,
    Portfolio,
    Shortfall,
    Strategies,
    compare_strategies,
)


class MonthlyRequest(Portfolio):
    reserve: Amount
    monthly_expenses: Amount
    confirmed: StrictBool
    preparation: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @field_validator("confirmed")
    @classmethod
    def require_confirmation(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Confirm assumptions and forecast coverage")
        return value


Choice = Literal["baseline", "avalanche", "snowball"]


class MonthlyPlan(BaseModel):
    preview_key: str | None = None
    issue: Literal["month", "incomplete", "excluded", "reserve", "shortfall"] | None = None
    through: date | None = None
    limiting_day: date | None = None
    months: int = 0
    limit: Amount | None = None
    plans: Strategies | None = None
    choice: Choice | None = None
    interest_saved: int | None = None
    payments: list[Extra] = Field(default_factory=list)


def _offset(start: date, day: date) -> int:
    return (day.year - start.year) * 12 + day.month - start.month


def monthly_plan(
    data: MonthlyRequest, forecast: CashflowForecastResponse, today: date
) -> MonthlyPlan:
    if data.start_month != today.isoformat()[:7]:
        return MonthlyPlan(issue="month")
    days = forecast.days
    if len(days) != max(COMPARISON_WINDOWS) or any(
        day.date != today + timedelta(days=i) for i, day in enumerate(days)
    ):
        return MonthlyPlan(issue="incomplete")
    end = days[-1].date
    if forecast.has_excluded_obligations or forecast.has_excluded_obligations_before_payday:
        return MonthlyPlan(issue="excluded", through=end)
    full = _offset(today, end) - int(end.day < monthrange(end.year, end.month)[1])
    if full < 1 or forecast.available_today_pln is None:
        return MonthlyPlan(issue="incomplete")
    months = min(full, max(loan.months for loan in data.loans))
    opening = forecast.opening_balance_pln
    caps = []
    for day in days:
        offset = _offset(today, day.date)
        # Ring-fence expenses even for partial months. Required installments
        # are already in the forecast. Never rely on today's net inflow at open.
        balance = min(opening, day.projected_balance_pln)
        opening = day.projected_balance_pln
        room = balance - data.reserve - (offset + 1) * data.monthly_expenses
        if room < 0:
            return MonthlyPlan(issue="reserve", through=end, limiting_day=day.date)
        if offset:
            # Earlier reservations still count in the final partial month.
            caps.append((room // min(offset, months), day.date))
    limit, day_at_limit = min(caps)
    window = ExtraWindow(months, min(limit, data.budget))
    plans = compare_strategies(data, window=window)
    result = MonthlyPlan(
        through=end,
        months=months,
        limit=window.limit,
        limiting_day=day_at_limit if limit <= window.limit else None,
        plans=plans,
    )
    base = plans.baseline
    if not isinstance(base, Completed):
        result.issue = "shortfall"
        return result
    choice: Choice = "baseline"
    best = base
    alternatives: list[tuple[Choice, Completed | Shortfall]] = [
        ("avalanche", plans.avalanche),
        ("snowball", plans.snowball),
    ]
    for mode, outcome in alternatives:
        if isinstance(outcome, Completed) and outcome.total < best.total:
            choice = mode
            best = outcome
    result.choice = choice
    result.interest_saved = base.interest - best.interest
    result.payments = window.payments.get(choice, [])
    return result
