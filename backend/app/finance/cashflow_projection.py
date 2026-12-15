"""Pure calculations on resolved daily movements and obligations."""

from datetime import date, timedelta

from app.finance.cashflow_schemas import (
    CashflowBudgetSummary,
    CashflowDay,
    CashflowForecastResponse,
    CashflowSuggestion,
    ForecastInstallment,
)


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
    omitted_expenses = [
        suggestion
        for suggestion in suggestions
        if suggestion.type == "expense"
        and suggestion.exclusion_reasons
        and suggestion.status != "matched_actual"
    ]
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
    lowest_before_payday = min(
        [CashflowDay(date=today, projected_balance_pln=opening_balance), *before_payday],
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
