import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal

from pydantic import BaseModel, Field, StrictInt, model_validator

from app.finance.bills_schemas import MAX_SAFE_MINOR
from app.finance.schemas import CashflowDay, CashflowForecastResponse


class CashflowScenarioInput(BaseModel):
    expense_date: date
    amount_pln_minor: StrictInt = Field(gt=0, le=MAX_SAFE_MINOR)


class FinanceScenarioInput(BaseModel):
    expense_date: date
    amount_minor: StrictInt = Field(gt=0, le=MAX_SAFE_MINOR)
    currency: Literal["PLN", "EUR", "USD"]
    installments: StrictInt = Field(default=1, ge=1, le=120)
    fx_rate: Decimal = Field(
        gt=0, lt=1000000, max_digits=12, decimal_places=6, allow_inf_nan=False
    )
    fee_pln_minor: StrictInt = Field(default=0, ge=0, le=MAX_SAFE_MINOR)

    @model_validator(mode="after")
    def validate_currency(self) -> "FinanceScenarioInput":
        if self.currency == "PLN" and self.fx_rate != 1:
            raise ValueError("Kurs PLN musi wynosić 1.")
        return self


class CashflowScenarioResult(BaseModel):
    baseline_minimum: CashflowDay
    scenario_minimum: CashflowDay
    first_negative_date: date | None
    opening_balance_negative: bool
    next_payday: date
    forecast_start: date
    forecast_end: date
    excluded_obligation_reasons: list[str]
    covers_day_before_payday: bool
    installments_outside_forecast: int = 0


def installment_payments(
    *, start: date, amount_minor: int, count: int, rate: Decimal, fee_pln_minor: int = 0
) -> list[tuple[date, int]]:
    """Split source minor units exactly and convert each payment with ledger rounding."""
    if not 1 <= count <= 120 or not 0 < amount_minor <= MAX_SAFE_MINOR:
        raise ValueError("Nieprawidłowa kwota lub liczba rat.")
    if not rate.is_finite() or not Decimal(0) < rate < Decimal(1000000):
        raise ValueError("Nieprawidłowy kurs waluty.")
    if not 0 <= fee_pln_minor <= MAX_SAFE_MINOR:
        raise ValueError("Nieprawidłowa prowizja.")
    if amount_minor < count:
        raise ValueError("Kwota jest zbyt mała dla wybranej liczby rat.")
    quotient, remainder = divmod(amount_minor, count)
    payments = []
    for index in range(count):
        month_index = start.year * 12 + start.month - 1 + index
        year, month0 = divmod(month_index, 12)
        if year > 9999:
            raise ValueError("Data raty wykracza poza kalendarz.")
        month = month0 + 1
        day = min(start.day, calendar.monthrange(year, month)[1])
        source_minor = quotient + (index < remainder)
        converted = int(
            (Decimal(source_minor) * rate).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
        )
        converted += fee_pln_minor if index == 0 else 0
        if converted > MAX_SAFE_MINOR:
            raise ValueError("Kwota po przeliczeniu jest zbyt duża.")
        payments.append((date(year, month, day), converted))
    total_pln = sum(amount for _, amount in payments)
    if total_pln == 0:
        raise ValueError("Kwota po przeliczeniu jest mniejsza niż jeden grosz.")
    if total_pln > MAX_SAFE_MINOR:
        raise ValueError("Łączna kwota po przeliczeniu jest zbyt duża.")
    return payments


def simulate_expense(
    forecast: CashflowForecastResponse, *, expense_date: date, amount_pln_minor: int
) -> CashflowScenarioResult:
    if not 0 < amount_pln_minor <= MAX_SAFE_MINOR:
        raise ValueError("Nieprawidłowa kwota wydatku.")
    return simulate_payments(forecast, payments=[(expense_date, amount_pln_minor)])


def simulate_payments(
    forecast: CashflowForecastResponse, *, payments: list[tuple[date, int]]
) -> CashflowScenarioResult:
    days = forecast.days
    if not payments or not days or not any(day.date == payments[0][0] for day in days):
        raise ValueError("Data wydatku jest poza horyzontem prognozy.")
    if any(amount < 0 or amount > MAX_SAFE_MINOR for _, amount in payments):
        raise ValueError("Nieprawidłowa kwota wydatku.")
    opening = CashflowDay(date=days[0].date, projected_balance_pln=forecast.opening_balance_pln)
    adjusted = [
        CashflowDay(
            date=day.date,
            projected_balance_pln=day.projected_balance_pln
            - sum(amount for payment_date, amount in payments if payment_date <= day.date),
        )
        for day in days
    ]

    def minimum(entries: list[CashflowDay]) -> CashflowDay:
        return min(entries, key=lambda point: (point.projected_balance_pln, point.date))

    return CashflowScenarioResult(
        baseline_minimum=minimum([opening, *days]),
        scenario_minimum=minimum([opening, *adjusted]),
        first_negative_date=next(
            (day.date for day in adjusted if day.projected_balance_pln < 0), None
        ),
        opening_balance_negative=opening.projected_balance_pln < 0,
        next_payday=forecast.next_payday,
        forecast_start=days[0].date,
        forecast_end=days[-1].date,
        excluded_obligation_reasons=forecast.excluded_obligation_reasons,
        covers_day_before_payday=days[-1].date >= forecast.next_payday - timedelta(days=1),
        installments_outside_forecast=sum(
            payment_date > days[-1].date for payment_date, _ in payments
        ),
    )
