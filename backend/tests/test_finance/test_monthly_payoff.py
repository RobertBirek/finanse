from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.finance import loan_router
from app.finance.cashflow_projection import COMPARISON_WINDOWS
from app.finance.monthly_payoff import MonthlyRequest, monthly_plan
from app.finance.repayment_strategy import Completed
from app.identity.router import get_current_user
from tests.test_finance.test_overpayment_liquidity import TODAY, forecast
from tests.test_finance.test_repayment_strategy import debt, plan

DAYS = max(COMPARISON_WINDOWS)
FLAT = (0,) * DAYS


def request(budget: int = 10000, fee: int = 1) -> MonthlyRequest:
    portfolio = plan(budget, debt(4000), debt(10000, 1200, fee))
    return MonthlyRequest(
        **portfolio.model_dump(), reserve=1000, monthly_expenses=500, confirmed=True
    )


def test_partial_month_and_fees_bound_every_payment() -> None:
    data = request()
    projection = forecast(changes=(*FLAT[:-1], -1001))
    original = projection.model_dump()
    result = monthly_plan(data, projection, TODAY)
    assert result.through == result.limiting_day == date(2027, 3, 28)
    assert result.months == 2
    assert result.limit == (10000 - 1001 - 1000 - 4 * 500) // 2
    assert result.choice == "avalanche"
    assert result.payments[0].loan == 1
    assert result.payments[0].principal + result.payments[0].fee == result.limit
    assert {p.month for p in result.payments} == {"2027-01", "2027-02"}
    assert result.plans and isinstance(result.plans.avalanche, Completed)
    assert result.interest_saved == result.plans.avalanche.savings + result.plans.avalanche.fees
    assert original == projection.model_dump()


def test_opening_before_income_and_budget_ceiling() -> None:
    projection = forecast(3001, (*FLAT[:3], 50000, *FLAT[4:]))
    result = monthly_plan(request(), projection, TODAY)
    assert result.limit == 1001 and result.limiting_day == date(2027, 1, 1)
    result = monthly_plan(request(3800), projection, TODAY)
    assert result.limiting_day is None
    assert 0 < result.payments[0].principal + result.payments[0].fee == result.limit < 1001
    assert monthly_plan(request(0), projection, TODAY).issue == "shortfall"


def test_avoid_net_loss_and_prefer_cheaper_snowball() -> None:
    data = request(fee=500)
    projection = forecast(changes=FLAT)
    result = monthly_plan(data, projection, TODAY)
    assert result.choice == "baseline" and not result.payments
    data.loans[0].rate_bps = 1100
    data.loans[1].fee = 5000
    assert monthly_plan(data, projection, TODAY).choice == "snowball"


def test_refuse_gaps_exclusions_and_reserve_breaches() -> None:
    data = request()
    projection = forecast(changes=FLAT)
    assert monthly_plan(data, projection, date(2027, 1, 1)).issue == "month"
    assert monthly_plan(data, forecast(), TODAY).issue == "incomplete"
    projection.has_excluded_obligations = True
    assert monthly_plan(data, projection, TODAY).issue == "excluded"
    projection.has_excluded_obligations = False
    projection.days[-1].date = TODAY
    assert monthly_plan(data, projection, TODAY).issue == "incomplete"
    result = monthly_plan(data, forecast(1499, (50000, *FLAT[1:])), TODAY)
    assert result.issue == "reserve" and result.limiting_day == TODAY
    assert not result.payments and result.choice is None


@pytest.mark.asyncio
async def test_owner_confirmation_and_no_store(monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()
    app.include_router(loan_router.router)
    db = object()
    user = SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    get = AsyncMock(return_value=forecast(changes=FLAT))
    monkeypatch.setattr(loan_router, "get_planning_forecast", get)
    monkeypatch.setattr(loan_router, "_local_today", lambda: TODAY)
    body = request().model_dump()
    path = "/loans/strategies/monthly"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for invalid in [
            {"confirmed": False},
            {"confirmed": 1},
            {"reserve": False},
            {"monthly_expenses": -1},
            {"user_id": str(uuid4())},
        ]:
            assert (await client.post(path, json={**body, **invalid})).status_code == 422
        get.assert_not_awaited()
        response = await client.post(path, json=body)
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["choice"] == "avalanche"
        get.assert_awaited_once_with(db, user.id, today=TODAY)
