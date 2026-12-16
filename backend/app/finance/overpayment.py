"""Stateless PLN annuity scenarios at a payment boundary, using 30/360."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.config import settings
from app.finance.loan_schemas import MAX_AMOUNT

Amount = Annotated[int, Field(strict=True, ge=0, le=MAX_AMOUNT)]
Positive = Annotated[int, Field(strict=True, gt=0, le=MAX_AMOUNT)]
MONTHLY_DENOMINATOR = 12 * 10_000


class Assumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of: date
    principal: Positive
    months: int = Field(strict=True, gt=0, le=settings.LOAN_PREVIEW_MAX_MONTHS)
    rate_bps: Amount
    extra: Amount
    fee: Amount
    change_after: Positive | None = None
    new_rate_bps: Amount | None = None

    @field_validator("as_of", mode="before")
    @classmethod
    def calendar_day(cls, value: object) -> date:
        if isinstance(value, date):
            return value
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError("Expected YYYY-MM-DD")
        return date.fromisoformat(value)

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.extra > self.principal or (not self.extra and self.fee):
            raise ValueError("Invalid payment or fee")
        if (self.change_after is None) != (self.new_rate_bps is None):
            raise ValueError("Both rate change fields are required")
        if self.change_after is not None and self.change_after >= self.months:
            raise ValueError("Rate change outside term")
        return self


class Scenario(BaseModel):
    months: int
    first: Amount
    after_change: Amount | None
    last: Amount
    interest: Amount
    total: Amount
    savings: int = 0


class Comparison(BaseModel):
    as_of: date
    baseline: Scenario
    lower: Scenario
    shorter: Scenario


def monthly_payment(balance: int, rate: int, months: int) -> int:
    with localcontext() as context:
        context.prec = 48
        r = Decimal(rate) / MONTHLY_DENOMINATOR
        amount = Decimal(balance)
        due = amount * r / (1 - (1 + r) ** -months) if rate else amount / months
        # A residual smaller than half a cent per month still has to be paid off.
        return max(1, int(due.to_integral_value(rounding=ROUND_HALF_UP)))


def installment_parts(balance: int, rate: int, payment: int, final: bool) -> tuple[int, int]:
    charge = (balance * rate + MONTHLY_DENOMINATOR // 2) // MONTHLY_DENOMINATOR
    principal = balance if final else min(balance, payment - charge)
    if principal <= 0:
        raise ValueError("Payment too small for cent precision")
    return principal, charge


def _plan(data: Assumptions, extra: int, months: int, fixed: int | None = None) -> Scenario:
    balance = data.principal - extra
    rate = data.rate_bps
    payment = fixed if fixed is not None else monthly_payment(balance, rate, months)
    interest = first = last = count = 0
    after_change = None
    while balance:
        if (
            count == data.change_after
            and data.new_rate_bps is not None
            and data.new_rate_bps != rate
        ):
            rate = data.new_rate_bps
            payment = monthly_payment(balance, rate, months - count)
        principal, charge = installment_parts(balance, rate, payment, count + 1 == months)
        last = principal + charge
        if not count:
            first = last
        if count == data.change_after:
            after_change = last
        interest += charge
        balance -= principal
        count += 1
    return Scenario(
        months=count,
        first=first,
        last=last,
        after_change=after_change,
        interest=interest,
        total=data.principal + interest + (data.fee if extra else 0),
    )


def compare(data: Assumptions) -> Comparison:
    base = _plan(data, 0, data.months)
    if not data.extra:
        return Comparison(as_of=data.as_of, baseline=base, lower=base, shorter=base)
    lower = _plan(data, data.extra, data.months)
    # Determine the shortened maturity at today's rate before repricing either plan.
    constant = data.model_copy(update={"change_after": None, "new_rate_bps": None})
    short = _plan(constant, data.extra, data.months, base.first)
    if data.change_after is not None and data.change_after < short.months:
        short = _plan(data, data.extra, short.months, base.first)
    for result in (lower, short):
        result.savings = base.total - result.total
    return Comparison(as_of=data.as_of, baseline=base, lower=lower, shorter=short)
