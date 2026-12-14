"""Cross-check the daily limit by replaying the balance in minor units."""

from datetime import date, timedelta
from random import Random

from app.finance.cashflow_projection import project_cashflow
from app.finance.cashflow_schemas import CashflowBudgetSummary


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
                day_changes={
                    today + timedelta(days=i): amount for i, amount in enumerate(changes)
                },
                suggestions=[],
                budgets=CashflowBudgetSummary(
                    total_budget_pln=0, total_spent_pln=0, remaining_pln=0
                ),
            )
            limit = forecast.safe_daily_limit_pln
            if horizon < remaining:
                assert limit is None
                continue
            assert limit is not None and limit >= 0
            before_payday = changes[:remaining]
            if limit:
                assert _can_spend(opening, before_payday, limit)
            assert not _can_spend(opening, before_payday, limit + 1)
