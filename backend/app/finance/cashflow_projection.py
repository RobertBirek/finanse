"""Pure calculations on resolved daily movements and obligations."""

from datetime import date, timedelta

from app.finance.cashflow_schemas import (
    CashflowBudgetSummary,
    CashflowDay,
    CashflowForecastResponse,
    CashflowShortfall,
    CashflowSuggestion,
    CashflowWindow,
    ForecastInstallment,
)

COMPARISON_WINDOWS = (30, 60, 90)


def _excluded_expenses(suggestions: list[CashflowSuggestion]) -> list[CashflowSuggestion]:
    return [
        item
        for item in suggestions
        if item.type == "expense" and item.exclusion_reasons and item.status != "matched_actual"
    ]


def _first_shortfall(opening: CashflowDay, days: list[CashflowDay]) -> CashflowShortfall | None:
    for day in [opening, *days]:
        if day.projected_balance_pln < 0:
            return CashflowShortfall(
                date=day.date, missing_pln=-day.projected_balance_pln, at_opening=day is opening
            )
    return None


def compare_windows(forecast: CashflowForecastResponse) -> list[CashflowWindow]:
    """Summarize one extended projection, including today's opening balance."""
    if len(forecast.days) != max(COMPARISON_WINDOWS):
        raise ValueError("Incomplete comparison horizon")
    omitted = _excluded_expenses(forecast.suggestions)
    loans = [row for row in forecast.loan_installments if row.status != "included"]
    windows = []
    for length in COMPARISON_WINDOWS:
        days = forecast.days[:length]
        end = days[-1]
        shortfall = forecast.first_shortfall
        windows.append(
            CashflowWindow(
                days=length,
                end_date=end.date,
                closing_balance_pln=end.projected_balance_pln,
                lowest_balance_pln=min(
                    forecast.opening_balance_pln, *(day.projected_balance_pln for day in days)
                ),
                first_shortfall=shortfall if shortfall and shortfall.date <= end.date else None,
                has_exclusions=any(
                    item.due_date is None or item.due_date <= end.date for item in omitted
                )
                or any(row.due_date <= end.date for row in loans),
            )
        )
    return windows


def project_cashflow(
    *,
    today: date,
    last_payday: date,
    next_payday: date,
    horizon_end: date,
    opening_balance: int,
    day_changes: dict[date, int],
    suggestions: list[CashflowSuggestion],
    budgets: CashflowBudgetSummary,
    installments: list[ForecastInstallment] | None = None,
) -> CashflowForecastResponse:
    installments = installments or []
    changes = day_changes.copy()
    for row in installments:
        if row.status == "included":
            changes[row.due_date] -= row.remaining_pln
    omitted_loans = [row for row in installments if row.status != "included"]
    balance = opening_balance
    days = []
    for day, change in sorted(changes.items()):
        balance += change
        days.append(CashflowDay(date=day, projected_balance_pln=balance))
    before_payday = [day for day in days if day.date < next_payday]
    covered_until_payday = horizon_end >= next_payday - timedelta(days=1)
    omitted_expenses = _excluded_expenses(suggestions)
    omitted_before_payday = any(
        expense.due_date is None or expense.due_date < next_payday for expense in omitted_expenses
    )
    omitted_before_payday |= any(row.due_date < next_payday for row in omitted_loans)
    projected_before_payday = (
        before_payday[-1].projected_balance_pln if covered_until_payday else None
    )
    daily_limit = None
    if covered_until_payday and not omitted_before_payday:
        tightest_daily_limit = min(
            day.projected_balance_pln // elapsed for elapsed, day in enumerate(before_payday, 1)
        )
        daily_limit = max(0, tightest_daily_limit) if opening_balance >= 0 else 0
    opening = CashflowDay(date=today, projected_balance_pln=opening_balance)
    lowest_before_payday = min(
        [opening, *before_payday],
        key=lambda day: day.projected_balance_pln,
    )
    exclusion_reasons = sorted(
        {reason for expense in omitted_expenses for reason in expense.exclusion_reasons}
        | {f"loan_{row.status}" for row in omitted_loans}
    )
    return CashflowForecastResponse(
        loan_installments=installments,
        last_payday=last_payday,
        next_payday=next_payday,
        opening_balance_pln=opening_balance,
        projected_balance_before_next_payday_pln=projected_before_payday,
        safe_daily_limit_pln=daily_limit,
        available_today_pln=(
            max(0, lowest_before_payday.projected_balance_pln) if daily_limit is not None else None
        ),
        first_shortfall=_first_shortfall(opening, days),
        lowest_balance_pln=min([opening_balance, *(day.projected_balance_pln for day in days)]),
        lowest_balance_before_payday=lowest_before_payday,
        days=days,
        suggestions=sorted(
            suggestions, key=lambda suggestion: (suggestion.due_date or date.max, suggestion.name)
        ),
        budgets=budgets,
        has_excluded_obligations=bool(exclusion_reasons),
        has_excluded_obligations_before_payday=omitted_before_payday,
        excluded_obligation_reasons=exclusion_reasons,
    )
