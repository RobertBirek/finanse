"""Cross-check the daily limit by replaying the balance in minor units."""

from datetime import date, timedelta
from random import Random
from uuid import uuid4

import pytest

from app.finance.cashflow_projection import compare_windows, project_cashflow
from app.finance.cashflow_schemas import (
    CashflowBudgetSummary,
    CashflowForecastResponse,
    CashflowSuggestion,
)


def _can_spend(opening: int, changes: list[int], limit: int) -> bool:
    if opening < 0:
        return False
    balance = opening
    for change in changes:
        balance += change - limit
        if balance < 0:
            return False
    return True


def test_daily_limit_is_maximal_or_withheld_for_short_horizons() -> None:
    rng = Random(20261214)
    payday = date(2027, 1, 1)
    for remaining in range(1, 32):
        today = payday - timedelta(days=remaining)
        for _ in range(100):
            horizon = rng.choice([1, 7, 30, 60, 90, remaining])
            opening = rng.randint(-500, 100_000)
            changes = [rng.randint(-30_000, 30_000) for _ in range(horizon)]
            forecast = project_cashflow(
                today=today,
                last_payday=date(2026, 12, 1),
                next_payday=payday,
                horizon_end=today + timedelta(days=horizon - 1),
                opening_balance=opening,
                day_changes={today + timedelta(days=i): amount for i, amount in enumerate(changes)},
                suggestions=[],
                budgets=CashflowBudgetSummary(
                    total_budget_pln=0, total_spent_pln=0, remaining_pln=0
                ),
            )
            limit = forecast.safe_daily_limit_pln
            if horizon < remaining:
                assert forecast.available_today_pln is None
                assert limit is None
                continue
            assert limit is not None and limit >= 0
            before_payday = changes[:remaining]
            available = forecast.available_today_pln
            assert available is not None and available >= 0
            if available:
                assert _can_spend(opening - available, before_payday, 0)
            assert not _can_spend(opening - available - 1, before_payday, 0)
            if limit:
                assert _can_spend(opening, before_payday, limit)
            assert not _can_spend(opening, before_payday, limit + 1)


def _projection(
    opening: int, changes: dict[int, int], omitted_day: int | None = None
) -> CashflowForecastResponse:
    today = date(2028, 2, 1)
    omitted = (
        []
        if omitted_day is None
        else [
            CashflowSuggestion(
                name="Plan",
                source_key="monthly",
                scheduled_item_id=uuid4(),
                type="expense",
                due_date=today + timedelta(days=omitted_day - 1),
                amount_pln=None,
                status="amount_unknown",
                included_in_forecast=False,
                exclusion_reasons=["recurring_amount_unknown"],
            )
        ]
    )
    return project_cashflow(
        today=today,
        last_payday=date(2028, 1, 5),
        next_payday=date(2028, 2, 5),
        horizon_end=today + timedelta(days=89),
        opening_balance=opening,
        day_changes={today + timedelta(days=i): changes.get(i + 1, 0) for i in range(90)},
        suggestions=omitted,
        budgets=CashflowBudgetSummary(total_budget_pln=0, total_spent_pln=0, remaining_pln=0),
    )


def test_today_is_capped_by_opening_and_early_low_before_later_income() -> None:
    assert _projection(55, {1: 500}).available_today_pln == 55
    result = _projection(10000, {2: -9000, 3: 20000, 5: -22000})
    assert result.available_today_pln == 1000
    assert result.safe_daily_limit_pln == 500
    assert result.first_shortfall is not None
    assert result.first_shortfall.date == date(2028, 2, 5)
    assert result.first_shortfall.missing_pln == 1000
    assert not result.first_shortfall.at_opening
    assert _projection(100, {}, 4).available_today_pln is None
    assert _projection(100, {}, 5).available_today_pln == 100


def test_opening_deficit_precedes_same_day_income() -> None:
    result = _projection(-1, {1: 1000})
    assert result.available_today_pln == 0
    assert result.first_shortfall and result.first_shortfall.at_opening
    assert result.first_shortfall.missing_pln == 1
    assert all(row.lowest_balance_pln == -1 for row in compare_windows(result))


def test_windows_distinguish_first_deficit_low_and_recovery() -> None:
    forecast = _projection(100, {30: -100, 31: -1, 60: -50, 90: 80}, 61)
    windows = compare_windows(forecast)
    assert [row.days for row in windows] == [30, 60, 90]
    assert [row.closing_balance_pln for row in windows] == [0, -51, 29]
    assert [row.lowest_balance_pln for row in windows] == [0, -51, -51]
    assert [row.has_exclusions for row in windows] == [False, False, True]
    assert windows[0].end_date == date(2028, 3, 1)
    assert windows[0].first_shortfall is None
    assert windows[1].first_shortfall == windows[2].first_shortfall
    assert windows[1].first_shortfall and windows[1].first_shortfall.missing_pln == 1
    with pytest.raises(ValueError, match="Incomplete"):
        compare_windows(forecast.model_copy(update={"days": forecast.days[:30]}))
