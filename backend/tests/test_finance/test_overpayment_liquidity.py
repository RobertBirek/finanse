from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.finance import loan_router
from app.finance.cashflow_projection import project_cashflow
from app.finance.cashflow_schemas import (
    CashflowBudgetSummary,
    CashflowForecastResponse,
    ForecastInstallment,
)
from app.finance.overpayment_liquidity import (
    Liquidity,
    LiquidityRequest,
    Unavailable,
    assess_liquidity,
)
from app.identity.router import get_current_user

TODAY = date(2026, 12, 29)
PAYDAY = date(2027, 1, 1)
DATA = {
    "as_of": TODAY.isoformat(),
    "principal": 100000,
    "months": 10,
    "rate_bps": 400,
    "extra": 4000,
    "fee": 100,
    "reserve": 2000,
}


def forecast(
    opening: int = 10000,
    changes: tuple[int, ...] = (-2000, -3000, 6000, 100000),
    installment: ForecastInstallment | None = None,
) -> CashflowForecastResponse:
    return project_cashflow(
        today=TODAY,
        last_payday=date(2026, 12, 1),
        next_payday=PAYDAY,
        horizon_end=TODAY + timedelta(days=len(changes) - 1),
        opening_balance=opening,
        day_changes={TODAY + timedelta(days=i): v for i, v in enumerate(changes)},
        suggestions=[],
        budgets=CashflowBudgetSummary(total_budget_pln=0, total_spent_pln=0, remaining_pln=0),
        installments=[installment] if installment else [],
    )


def test_dip_before_income_and_payday_exclusion() -> None:
    plan = forecast()
    original = plan.model_dump()
    result = assess_liquidity(LiquidityRequest.model_validate(DATA), plan, TODAY)
    assert result == Liquidity(
        next_payday=PAYDAY,
        limit_pln=2900,
        minimum_pln=900,
        minimum_date=date(2026, 12, 30),
        before_payday_pln=6900,
        reserve_gap_pln=1100,
        first_breach=date(2026, 12, 30),
    )
    assert plan.model_dump() == original


@pytest.mark.parametrize(
    ("opening", "changes", "offset", "limit"),
    [
        (10000, (3000, 5000, 1000), 0, 7900),
        (10000, (3000, 5000, 1000), 1, 10900),
        (10000, (3000, 5000, 1000), 2, 15900),
        (10000, (-9000, 20000, 1000), 2, 0),
        (-1, (50000, 5000, 1000), 1, 0),
        (200000, (0, 0, 0), 0, 100000),
        (2050, (0, 0, 0), 0, 0),
    ],
)
def test_maximum_respects_opening_balance_and_reserve(
    opening: int, changes: tuple[int, ...], offset: int, limit: int
) -> None:
    plan = forecast(opening, changes)
    request = LiquidityRequest.model_validate({**DATA, "as_of": TODAY + timedelta(days=offset)})
    result = assess_liquidity(request, plan, TODAY)
    assert isinstance(result, Liquidity)
    assert result.limit_pln == limit


def test_installment_deducted_once_or_limit_withheld() -> None:
    item = ForecastInstallment(
        loan_id=uuid4(),
        loan_name="Test",
        installment_id=uuid4(),
        due_date=TODAY,
        remaining_pln=700,
        status="included",
    )
    data = LiquidityRequest.model_validate(DATA)
    result = assess_liquidity(data, forecast(installment=item), TODAY)
    assert isinstance(result, Liquidity) and result.limit_pln == 2200
    item.status = "possible_duplicate"
    assert assess_liquidity(data, forecast(installment=item), TODAY) == Unavailable(
        next_payday=PAYDAY, reason="excluded"
    )
    assert assess_liquidity(data, forecast(changes=(0,)), TODAY) == Unavailable(
        next_payday=PAYDAY, reason="incomplete"
    )
    for day in (TODAY - timedelta(days=1), PAYDAY):
        assert assess_liquidity(
            data.model_copy(update={"as_of": day}), forecast(), TODAY
        ) == Unavailable(next_payday=PAYDAY, reason="outside_cycle")


async def test_liquidity_uses_authenticated_owner_only(monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()
    app.include_router(loan_router.router)
    db = object()
    user = SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    path = "/loans/overpayment/liquidity"
    get = AsyncMock(side_effect=[forecast(), forecast(20000)])
    monkeypatch.setattr(loan_router, "get_cashflow_forecast", get)
    monkeypatch.setattr(loan_router, "_local_today", lambda: TODAY)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for invalid in [{"reserve": -1}, {"reserve": False}, {"user_id": str(uuid4())}]:
            assert (await client.post(path, json={**DATA, **invalid})).status_code == 422
        get.assert_not_awaited()
        for limit in [2900, 12900]:
            user.id = uuid4()
            response = await client.post(path, json=DATA)
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["liquidity"]["limit_pln"] == limit
            get.assert_awaited_with(db, user.id, today=TODAY)
        assert get.await_count == 2
