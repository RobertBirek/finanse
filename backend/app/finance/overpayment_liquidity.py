"""One-off principal payment against the existing household forecast."""

from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from app.finance.cashflow_schemas import CashflowForecastResponse
from app.finance.loan_schemas import MAX_AMOUNT
from app.finance.overpayment import Amount, Assumptions, Comparison


class LiquidityRequest(Assumptions):
    reserve: Amount


class Unavailable(BaseModel):
    next_payday: date
    reason: Literal["outside_cycle", "incomplete", "excluded", "out_of_range"]


class Liquidity(BaseModel):
    next_payday: date
    limit_pln: Amount
    minimum_pln: int
    minimum_date: date
    before_payday_pln: int
    reserve_gap_pln: Amount
    first_breach: date | None


class LiquidityComparison(Comparison):
    liquidity: Liquidity | Unavailable


def assess_liquidity(
    data: LiquidityRequest, forecast: CashflowForecastResponse, today: date
) -> Liquidity | Unavailable:
    payday = forecast.next_payday
    if not today <= data.as_of < payday:
        return Unavailable(next_payday=payday, reason="outside_cycle")
    if forecast.has_excluded_obligations_before_payday:
        return Unavailable(next_payday=payday, reason="excluded")
    days = [day for day in forecast.days if day.date < payday]
    if (
        forecast.available_today_pln is None
        or forecast.projected_balance_before_next_payday_pln is None
        or len(days) != (payday - today).days
        or any(day.date != today + timedelta(days=i) for i, day in enumerate(days))
    ):
        return Unavailable(next_payday=payday, reason="incomplete")

    # Debit at the start of the selected day. Do not rely on same-day income.
    # Scheduled installments are already included in the projection.
    index = (data.as_of - today).days
    balances = [forecast.opening_balance_pln, *(day.projected_balance_pln for day in days)]
    earlier = balances[:index]
    affected = balances[index:]
    headroom = min(affected) - data.reserve - data.fee
    limit = min(data.principal, max(0, headroom))
    if earlier and min(earlier) < data.reserve:
        limit = 0

    cost = data.extra + data.fee
    points = [(today, forecast.opening_balance_pln)]
    for day in days:
        if day.date == data.as_of:
            points.append((day.date, balances[index] - cost))
        debit = cost if day.date >= data.as_of else 0
        points.append((day.date, day.projected_balance_pln - debit))
    minimum_date, minimum = min(points, key=lambda point: point[1])
    breach = next((day for day, amount in points if amount < data.reserve), None)
    gap = max(0, data.reserve - minimum)
    closing = points[-1][1]
    if max(abs(minimum), abs(closing), gap) > MAX_AMOUNT:
        return Unavailable(next_payday=payday, reason="out_of_range")
    return Liquidity(
        next_payday=payday,
        limit_pln=limit,
        minimum_pln=minimum,
        minimum_date=minimum_date,
        before_payday_pln=closing,
        reserve_gap_pln=gap,
        first_breach=breach,
    )
