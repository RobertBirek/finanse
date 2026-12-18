"""PLN portfolio scenarios at month boundaries, without account or ledger access."""

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.finance.overpayment import Amount, Positive, installment_parts, monthly_payment


class Debt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    principal: Positive
    months: int = Field(strict=True, gt=0, le=settings.LOAN_PREVIEW_MAX_MONTHS)
    rate_bps: Amount
    fee: Amount


class Portfolio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_month: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    budget: Amount
    loans: list[Debt] = Field(min_length=2, max_length=settings.LOAN_STRATEGY_MAX_LOANS)


class Extra(BaseModel):
    month: str
    loan: int
    principal: Positive
    fee: Amount


@dataclass
class ExtraWindow:
    months: int
    limit: int
    payments: dict[str, list[Extra]] = field(default_factory=dict)


class Shortfall(BaseModel):
    month: str
    missing: Positive


class Payoff(BaseModel):
    loan: int
    month: str


class Completed(BaseModel):
    end_month: str
    interest: Amount
    fees: Amount
    total: Amount
    savings: int | None = None
    payoff: list[Payoff]
    first_month_extra_with_fees: Amount
    first_extra: int | None


class Strategies(BaseModel):
    baseline: Completed | Shortfall
    avalanche: Completed | Shortfall
    snowball: Completed | Shortfall


def _month(start: str, offset: int) -> str:
    year, month = map(int, start.split("-"))
    years, index = divmod(month - 1 + offset, 12)
    return date(year + years, index + 1, 1).isoformat()[:7]


def _simulate(
    data: Portfolio,
    payments: list[int],
    mode: Literal["baseline", "avalanche", "snowball"],
    window: ExtraWindow | None = None,
) -> Completed | Shortfall:
    loans = data.loans
    balances = [loan.principal for loan in loans]
    interest = fees = 0
    payoff: list[Payoff] = []
    first_extra = None
    first_month_extra = 0
    for step in range(1, max(loan.months for loan in loans) + 1):
        month = _month(data.start_month, step)
        available = data.budget
        # Reserve every required payment before assigning any surplus.
        for i, loan in enumerate(loans):
            if not balances[i]:
                continue
            principal, charge = installment_parts(
                balances[i], loan.rate_bps, payments[i], step == loan.months
            )
            balances[i] -= principal
            interest += charge
            available -= principal + charge
            if not balances[i]:
                payoff.append(Payoff(loan=i, month=month))
        if available < 0:
            return Shortfall(month=month, missing=-available)
        if mode == "baseline" and window is not None and step <= window.months:
            # A constant cap must fit after required payments even without early closures.
            window.limit = min(window.limit, available)
        if mode != "baseline":
            if window is not None:
                available = min(available, window.limit) if step <= window.months else 0
            active = [i for i, balance in enumerate(balances) if balance]
            # Stable sort breaks ties by form order. Never skip the priority loan.
            for i in sorted(
                active, key=lambda i: -loans[i].rate_bps if mode == "avalanche" else balances[i]
            ):
                fee = loans[i].fee
                extra = min(balances[i], available - fee)
                if extra <= 0:
                    break
                if first_extra is None:
                    first_extra = i
                if window is not None:
                    window.payments.setdefault(mode, []).append(
                        Extra(month=month, loan=i, principal=extra, fee=fee)
                    )
                balances[i] -= extra
                if step == 1:
                    first_month_extra += extra + fee
                fees += fee
                available -= extra + fee
                if not balances[i]:
                    payoff.append(Payoff(loan=i, month=month))
        if not any(balances):
            return Completed(
                end_month=month,
                interest=interest,
                fees=fees,
                total=sum(loan.principal for loan in loans) + interest + fees,
                payoff=payoff,
                first_extra=first_extra,
                first_month_extra_with_fees=first_month_extra,
            )
    raise ValueError("Unpaid balance after maturity")


def compare_strategies(data: Portfolio, *, window: ExtraWindow | None = None) -> Strategies:
    _month(data.start_month, 0)
    payments = [monthly_payment(x.principal, x.rate_bps, x.months) for x in data.loans]
    base = _simulate(data, payments, "baseline", window)
    avalanche = _simulate(data, payments, "avalanche", window)
    snowball = _simulate(data, payments, "snowball", window)
    if isinstance(base, Completed):
        for result in (avalanche, snowball):
            if isinstance(result, Completed):
                result.savings = base.total - result.total
    return Strategies(baseline=base, avalanche=avalanche, snowball=snowball)
