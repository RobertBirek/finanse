from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.config import settings
from app.finance.loan_router import router
from app.finance.overpayment import Assumptions, Comparison, compare
from app.identity.router import get_current_user

DATA = {
    "as_of": "2026-01-01",
    "principal": 1000000,
    "months": 12,
    "rate_bps": 1200,
    "extra": 200000,
    "fee": 0,
}


def simulate(**updates: Any) -> Comparison:
    return compare(Assumptions.model_validate({**DATA, **updates}))


def test_annuity_and_rounding() -> None:
    result = simulate()
    assert (result.baseline.first, result.baseline.last, result.baseline.interest) == (
        88849,
        88847,
        66186,
    )
    assert (result.lower.first, result.lower.savings) == (71079, 13238)
    assert (result.shorter.months, result.shorter.last, result.shorter.savings) == (
        10,
        42990,
        23555,
    )
    assert simulate(fee=25000).shorter.savings == -1445
    assert simulate(principal=50, extra=0, months=1).baseline.interest == 1


@pytest.mark.parametrize("rate", [0, 100, 1200, 2000])
@pytest.mark.parametrize("extra", [0, 1, 200000, 900000, 1000000])
@pytest.mark.parametrize("change", [None, 3, 11])
def test_conservation(rate: int, extra: int, change: int | None) -> None:
    result = simulate(
        rate_bps=rate, extra=extra, change_after=change, new_rate_bps=0 if change else None
    )
    if not extra:
        assert result.baseline == result.lower == result.shorter
    for plan in (result.baseline, result.lower, result.shorter):
        advance = 0 if plan is result.baseline else extra
        if not plan.months:
            assert advance == 1000000 and plan.interest == plan.last == 0
            continue
        payments = plan.first * (plan.months - 1) + plan.last
        if change and plan.months > change:
            assert plan.after_change is not None
            payments += (plan.after_change - plan.first) * (plan.months - change - 1)
        assert payments + advance == plan.total == 1000000 + plan.interest
        assert plan.savings == result.baseline.total - plan.total


@pytest.mark.parametrize(
    "updates",
    [
        {"months": settings.LOAN_PREVIEW_MAX_MONTHS + 1},
        {"rate_bps": True},
        {"principal": 1.1},
        {"principal": 0},
        {"fee": -1},
        {"extra": 1000001},
        {"extra": 0, "fee": 1},
        {"change_after": 1},
        {"new_rate_bps": 100},
        {"new_rate_bps": 100, "change_after": 12},
        {"loan_id": "other"},
        {"as_of": "2026-02-29"},
    ],
)
def test_invalid(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        simulate(**updates)


async def test_stateless_route() -> None:
    app = FastAPI()
    app.include_router(router)
    path = "/loans/overpayment/preview"

    def anonymous() -> None:
        raise HTTPException(401)

    app.dependency_overrides[get_current_user] = anonymous
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(path, json=DATA)).status_code == 401
        for user, extra in [("A", 0), ("B", 1000000), ("A", 0)]:
            app.dependency_overrides[get_current_user] = lambda user=user: user
            response = await client.post(path, json={**DATA, "extra": extra})
            assert response.headers["cache-control"] == "no-store"
            assert response.json() == simulate(extra=extra).model_dump(mode="json")
        for key in DATA:
            assert (
                await client.post(path, json={k: v for k, v in DATA.items() if k != key})
            ).status_code == 422


def test_last_cent_and_repricing() -> None:
    result = simulate(extra=999999)
    assert result.lower.months == result.shorter.months == 1
    assert result.lower.last == result.shorter.last == 1
    result = simulate(change_after=3, new_rate_bps=1800)
    assert result.shorter.months == 10
    for plan in (result.baseline, result.lower):
        assert plan.after_change is not None and plan.after_change > plan.first
    # The original last payment is smaller. Repricing spreads the remaining
    # balance over seven full months, so compare against that same maturity.
    balance = 800000
    for _ in range(3):
        balance -= 88849 - (balance + 50) // 100
    assert result.shorter.after_change == round(balance * 0.015 / (1 - 1.015**-7))
    unchanged = simulate(change_after=3, new_rate_bps=1200)
    assert unchanged.shorter.total == simulate().shorter.total
    with pytest.raises(ValidationError):
        simulate(as_of=0)
