from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.finance import loan_router
from app.finance.overpayment import Assumptions, compare
from app.finance.repayment_strategy import Completed, Debt, Portfolio, Shortfall, compare_strategies
from app.identity.router import get_current_user


def debt(principal: int, rate: int = 0, fee: int = 0, months: int = 4) -> Debt:
    return Debt(principal=principal, rate_bps=rate, fee=fee, months=months)


def plan(budget: int, *loans: Debt) -> Portfolio:
    return Portfolio(start_month="2026-12", budget=budget, loans=list(loans))


def test_priority_and_reference_annuity() -> None:
    data = plan(5000, debt(4000), debt(10000, 1200))
    result = compare_strategies(data)
    assert isinstance(result.baseline, Completed)
    assert isinstance(result.avalanche, Completed)
    assert isinstance(result.snowball, Completed)
    assert result.avalanche.first_extra == 1
    assert result.snowball.first_extra == 0
    assert result.baseline.end_month == "2027-04"
    assert result.avalanche.total < result.snowball.total < result.baseline.total
    reference = compare(
        Assumptions(as_of="2026-12-31", principal=10000, months=4, rate_bps=1200, fee=0, extra=0)
    )
    assert result.baseline.interest == reference.baseline.interest


def test_ties_and_two_fees_in_same_month() -> None:
    data = plan(8200, debt(4000, fee=100), debt(4000, fee=100))
    result = compare_strategies(data)
    for scenario in [result.avalanche, result.snowball]:
        assert isinstance(scenario, Completed)
        assert scenario.end_month == "2027-01"
        assert scenario.first_extra == 0
        assert scenario.fees == 200 and scenario.savings == -200
        assert [x.loan for x in scenario.payoff] == [0, 1]


def test_fee_is_not_charged_without_extra_and_unused_budget_is_not_carried() -> None:
    result = compare_strategies(plan(2100, debt(4000, fee=100), debt(4000)))
    assert isinstance(result.avalanche, Completed)
    assert result.avalanche.first_extra is None
    assert result.avalanche.fees == 0
    assert result.avalanche.end_month == "2027-04"


def test_released_installment_is_reused_and_last_cent_can_exceed_budget() -> None:
    result = compare_strategies(plan(2000, debt(1000, months=1), debt(4000)))
    assert isinstance(result.snowball, Completed)
    assert result.snowball.end_month == "2027-03"
    short = compare_strategies(plan(2000, debt(4001), debt(4000)))
    assert (
        short.baseline == short.avalanche == short.snowball == Shortfall(month="2027-04", missing=1)
    )


@pytest.mark.parametrize("principal", [10000, 12345, 1000000])
@pytest.mark.parametrize("rate", [0, 1, 2000])
@pytest.mark.parametrize("budget", [0, 8000, 12000, 400000])
def test_conservation(principal: int, rate: int, budget: int) -> None:
    data = plan(budget, debt(principal, rate, fee=100), debt(20000, 800, fee=50))
    results = compare_strategies(data)
    for item in (results.baseline, results.avalanche, results.snowball):
        if isinstance(item, Completed):
            assert item.total == principal + 20000 + item.interest + item.fees
            assert sorted(x.loan for x in item.payoff) == [0, 1]
            assert item.end_month == item.payoff[-1].month
            assert item.total <= budget * int(item.end_month[-2:])


@pytest.mark.parametrize(
    "invalid", [{"budget": True}, {"loans": []}, {"start_month": "2026-13"}, {"user_id": "x"}]
)
def test_bad_inputs(invalid: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Portfolio.model_validate({**plan(0, debt(1), debt(2)).model_dump(), **invalid})


@pytest.mark.asyncio
async def test_preview_requires_auth_and_never_uses_saved_loans() -> None:
    app = FastAPI()
    app.include_router(loan_router.router)

    def deny() -> None:
        raise HTTPException(401)

    app.dependency_overrides[get_current_user] = deny
    path = "/loans/strategies/preview"
    body = plan(10000, debt(1000), debt(2000)).model_dump()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(path, json=body)).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
        assert (await client.post(path, json={**body, "start_month": "9999-12"})).status_code == 422
        body["loans"][0]["loan_id"] = "x"
        assert (await client.post(path, json=body)).status_code == 422
        del body["loans"][0]["loan_id"]
        response = await client.post(path, json=body)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["avalanche"]["total"] == 3000
