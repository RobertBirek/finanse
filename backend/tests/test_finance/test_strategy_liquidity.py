from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.finance import loan_router
from app.finance.repayment_strategy import compare_strategies
from app.finance.strategy_liquidity import funding_check
from app.identity.router import get_current_user
from tests.test_finance.test_overpayment_liquidity import TODAY, forecast
from tests.test_finance.test_repayment_strategy import debt, plan


def test_fee_once_earlier_dip_and_missing_forecast() -> None:
    plans = compare_strategies(plan(8200, debt(4000, fee=100), debt(4000, fee=100)))
    funding = funding_check(plans, forecast(), 2000)
    assert funding.available == 3000
    assert funding.avalanche_gap == funding.snowball_gap == 3200
    assert funding_check(plans, forecast(changes=(0,)), 0).available is None
    omitted = forecast().model_copy(update={"has_excluded_obligations_before_payday": True})
    assert funding_check(plans, omitted, 0).snowball_gap is None
    assert funding_check(plans, forecast(opening=-1), 0).avalanche_gap == 11201


def test_no_monthly_budget_no_reservation_estimate() -> None:
    plans = compare_strategies(plan(0, debt(100), debt(100)))
    assert funding_check(plans, forecast(), 0).avalanche_gap is None


@pytest.mark.asyncio
async def test_funding_only_by_request_for_authenticated_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = FastAPI()
    app.include_router(loan_router.router)
    db = object()
    user = SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    get = AsyncMock(return_value=forecast())
    monkeypatch.setattr(loan_router, "get_cashflow_forecast", get)
    monkeypatch.setattr(loan_router, "_local_today", lambda: TODAY)
    body = plan(8200, debt(4000, fee=100), debt(4000, fee=100)).model_dump()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/loans/strategies/preview", json=body)).status_code == 200
        path = "/loans/strategies/liquidity"
        for invalid in [
            {"reserve": -1},
            {"reserve": False},
            {"reserve": 0, "user_id": str(uuid4())},
        ]:
            assert (await client.post(path, json={**body, **invalid})).status_code == 422
        get.assert_not_awaited()
        response = await client.post(path, json={**body, "reserve": 0})
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["funding"]["avalanche_gap"] == 1200
        get.assert_awaited_once_with(db, user.id, today=TODAY)
