"""Reconcile active PLN schedules with a single owner's planning forecast."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from hashlib import sha256
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.config import settings
from app.finance.cashflow_projection import COMPARISON_WINDOWS
from app.finance.cashflow_schemas import CashflowForecastResponse, ForecastInstallment
from app.finance.loan_schemas import LoanDetailResponse, OverpaymentOption
from app.finance.monthly_payoff import MonthlyRequest


class PreparedLoan(BaseModel):
    id: UUID
    name: str
    revision: UUID | None
    option: OverpaymentOption | None = None
    issue: (
        Literal[
            "schedule",
            "unpaid",
            "partial",
            "advance",
            "forecast",
            "duplicate",
            "account",
            "settled",
        ]
        | None
    ) = None
    checked: int = 0


class Preparation(BaseModel):
    today: date
    through: date
    loans: list[PreparedLoan]
    issue: Literal["incomplete", "excluded", "review", "few", "many"] | None = None
    token: str | None = None

    def matches(self, data: MonthlyRequest) -> bool:
        return bool(
            self.token
            and self.token == data.preparation
            and data.start_month == self.today.isoformat()[:7]
            and [(r.option.principal_pln, r.option.months) for r in self.loans if r.option]
            == [(x.principal, x.months) for x in data.loans]
        )


def _review(
    loan: LoanDetailResponse, entries: list[ForecastInstallment], today: date, end: date
) -> PreparedLoan:
    result = PreparedLoan(id=loan.id, name=loan.name, revision=loan.active_schedule_revision_id)
    rows = loan.installments
    month = today.replace(day=1)
    if not rows:
        result.issue = "schedule"
    elif any(r.payment_status == "partial" for r in rows):
        result.issue = "partial"
    elif any(r.due_date > today and r.payment_status == "paid" for r in rows):
        result.issue = "advance"
    elif all(r.payment_status == "paid" for r in rows) and not entries:
        result.issue = "settled"
    elif any(r.due_date.replace(day=1) <= month and r.payment_status != "paid" for r in rows):
        result.issue = "unpaid"
    if result.issue:
        return result
    options = [
        o
        for o in loan.overpayment_options
        if o.due_date.replace(day=1) == month and o.due_date <= today
    ]
    if not result.revision or len(options) != 1:
        result.issue = "schedule"
        return result
    expected = Counter(
        (r.id, r.due_date, r.remaining_pln)
        for r in rows
        if today <= r.due_date <= end and r.remaining_pln > 0
    )
    actual = Counter((r.installment_id, r.due_date, r.remaining_pln) for r in entries)
    if any(r.status == "possible_duplicate" for r in entries):
        result.issue = "duplicate"
    elif any(r.status != "included" for r in entries):
        result.issue = "account"
    elif not expected or actual != expected or any(v != 1 for v in expected.values()):
        result.issue = "forecast"
    else:
        result.checked = len(expected)
        result.option = options[0]
    return result


def prepare(
    owner: UUID, details: list[LoanDetailResponse], forecast: CashflowForecastResponse, today: date
) -> Preparation:
    end = today + timedelta(days=max(COMPARISON_WINDOWS) - 1)
    grouped: dict[UUID, list[ForecastInstallment]] = defaultdict(list)
    for entry in forecast.loan_installments:
        grouped[entry.loan_id].append(entry)
    rows = [
        _review(loan, grouped.pop(loan.id, []), today, end) for loan in details if loan.is_active
    ]
    result = Preparation(today=today, through=end, loans=rows)
    count = sum(row.option is not None for row in rows)
    if (
        grouped
        or len(forecast.days) != max(COMPARISON_WINDOWS)
        or any(day.date != today + timedelta(days=i) for i, day in enumerate(forecast.days))
    ):
        result.issue = "incomplete"
    elif any(row.issue not in (None, "settled") for row in rows):
        result.issue = "review"
    elif forecast.has_excluded_obligations or forecast.has_excluded_obligations_before_payday:
        result.issue = "excluded"
    elif forecast.available_today_pln is None:
        result.issue = "incomplete"
    elif count < 2:
        result.issue = "few"
    elif count > settings.LOAN_STRATEGY_MAX_LOANS:
        result.issue = "many"
    else:
        # Bind confirmation to the owner's balances, exact installments and revisions.
        stamp = sha256(owner.bytes)
        stamp.update(result.model_dump_json().encode())
        stamp.update(str(forecast.opening_balance_pln).encode())
        for item in [*forecast.days, *forecast.loan_installments]:
            stamp.update(item.model_dump_json().encode())
        result.token = stamp.hexdigest()
    return result
