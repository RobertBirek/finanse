"""Ring-fence only the first month's optional payments against today's forecast."""

from datetime import date

from pydantic import BaseModel

from app.finance.cashflow_schemas import CashflowForecastResponse
from app.finance.overpayment import Amount
from app.finance.repayment_strategy import Completed, Portfolio, Strategies


class FundingRequest(Portfolio):
    reserve: Amount


class Funding(BaseModel):
    next_payday: date
    available: Amount | None = None
    avalanche_gap: Amount | None = None
    snowball_gap: Amount | None = None


class FundedStrategies(Strategies):
    funding: Funding


def funding_check(plans: Strategies, forecast: CashflowForecastResponse, reserve: int) -> Funding:
    payday = forecast.next_payday
    if forecast.available_today_pln is None or forecast.has_excluded_obligations_before_payday:
        return Funding(next_payday=payday)
    minimum = forecast.lowest_balance_before_payday.projected_balance_pln

    def gap(plan: object) -> int | None:
        if not isinstance(plan, Completed):
            return None
        return max(0, reserve + plan.first_month_extra_with_fees - minimum)

    return Funding(
        next_payday=payday,
        available=max(0, minimum - reserve),
        avalanche_gap=gap(plans.avalanche),
        snowball_gap=gap(plans.snowball),
    )
