from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from app.advisor import router as routes
from app.database import get_db
from app.finance.schemas import CashflowBudgetSummary, CashflowDay, CashflowForecastResponse
from app.identity.router import get_current_user


def _forecast() -> CashflowForecastResponse:
    return CashflowForecastResponse(
        opening_balance_pln=25000,
        last_payday=date(2026, 10, 10),
        next_payday=date(2026, 11, 10),
        projected_balance_before_next_payday_pln=None,
        safe_daily_limit_pln=None,
        lowest_balance_pln=12000,
        lowest_balance_before_payday=CashflowDay(
            date=date(2026, 11, 3), projected_balance_pln=12000
        ),
        days=[
            CashflowDay(date=date(2026, 11, 2), projected_balance_pln=20000),
            CashflowDay(date=date(2026, 11, 3), projected_balance_pln=12000),
        ],
        suggestions=[],
        budgets=CashflowBudgetSummary(total_budget_pln=0, total_spent_pln=0, remaining_pln=0),
        has_excluded_obligations=True,
        excluded_obligation_reasons=["recurring_amount_unknown"],
    )


def test_one_off_expense_only_changes_later_closing_balances():
    from app.finance.cashflow_scenario import simulate_expense

    forecast = _forecast()
    result = simulate_expense(forecast, expense_date=date(2026, 11, 2), amount_pln_minor=15000)
    assert result.baseline_minimum is not None
    assert result.baseline_minimum.projected_balance_pln == 12000
    assert result.scenario_minimum.projected_balance_pln == -3000
    assert result.scenario_minimum.date == result.first_negative_date == date(2026, 11, 3)
    assert not result.covers_day_before_payday
    assert result.excluded_obligation_reasons == ["recurring_amount_unknown"]
    assert [day.projected_balance_pln for day in forecast.days] == [20000, 12000]


def test_last_day_is_allowed_and_opening_deficit_is_separate():
    from app.finance.cashflow_scenario import simulate_expense

    forecast = _forecast().model_copy(update={"opening_balance_pln": -100})
    result = simulate_expense(forecast, expense_date=date(2026, 11, 3), amount_pln_minor=1000)
    assert result.opening_balance_negative
    assert result.scenario_minimum.projected_balance_pln == -100
    assert result.first_negative_date is None


@pytest.mark.parametrize("day", [1, 4])
def test_date_outside_forecast_rejected(day):
    from app.finance.cashflow_scenario import simulate_expense

    with pytest.raises(ValueError, match="horyzon"):
        simulate_expense(_forecast(), expense_date=date(2026, 11, day), amount_pln_minor=1000)


async def test_scenario_http_validates_input_and_does_not_write_or_call_openai(monkeypatch):
    db = AsyncMock()
    owner = SimpleNamespace(id=uuid4())
    forecast = AsyncMock(return_value=_forecast())
    model = AsyncMock()
    monkeypatch.setattr(routes, "get_cashflow_forecast", forecast)
    monkeypatch.setattr(routes, "explain_facts", model)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: owner
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        path = "/decisions/cashflow-scenario"
        assert (
            await client.post(
                path,
                json={
                    "expense_date": "2026-11-03",
                    "amount_pln_minor": True,
                },
            )
        ).status_code == 422
        forecast.assert_not_awaited()
        assert (
            await client.post(
                path,
                json={
                    "expense_date": "2026-11-04",
                    "amount_pln_minor": 15000,
                },
            )
        ).status_code == 422
        response = await client.post(
            path,
            json={
                "expense_date": "2026-11-03",
                "amount_pln_minor": 15000,
            },
        )
    assert response.status_code == 200
    assert response.json()["scenario_minimum"]["projected_balance_pln"] == -3000
    assert forecast.await_count == 2
    forecast.assert_awaited_with(db, owner.id)
    assert db.mock_calls == []
    model.assert_not_awaited()


def test_installments_split_minor_units_and_keep_end_of_month():
    from decimal import Decimal

    from app.finance.cashflow_scenario import installment_payments

    assert installment_payments(
        start=date(2028, 1, 31),
        amount_minor=1001,
        count=3,
        rate=Decimal("4.0"),
        fee_pln_minor=25,
    ) == [
        (date(2028, 1, 31), 1361),
        (date(2028, 2, 29), 1336),
        (date(2028, 3, 31), 1332),
    ]


def test_installment_conversion_uses_decimal_half_even():
    from decimal import Decimal

    from app.finance.cashflow_scenario import installment_payments

    assert installment_payments(
        start=date(2026, 11, 2), amount_minor=3, count=2, rate=Decimal("0.5")
    ) == [(date(2026, 11, 2), 1), (date(2026, 12, 2), 0)]

    with pytest.raises(ValueError, match="mniejsza niż jeden grosz"):
        installment_payments(
            start=date(2026, 11, 2), amount_minor=1, count=1, rate=Decimal("0.001")
        )


def test_installments_beyond_forecast_are_explicit_and_do_not_change_forecast():
    from app.finance.cashflow_scenario import simulate_payments

    result = simulate_payments(
        _forecast(),
        payments=[
            (date(2026, 11, 2), 1000),
            (date(2026, 12, 2), 1000),
        ],
    )
    assert result.scenario_minimum.projected_balance_pln == 11000
    assert result.installments_outside_forecast == 1
    assert result.excluded_obligation_reasons == ["recurring_amount_unknown"]


async def test_finance_scenario_endpoint_converts_and_keeps_incomplete_forecast(monkeypatch):
    from app.finance import router as finance_routes

    owner = SimpleNamespace(id=uuid4())
    db = AsyncMock()
    forecast = AsyncMock(return_value=_forecast())
    monkeypatch.setattr(finance_routes, "get_cashflow_forecast", forecast)
    app = FastAPI()
    app.include_router(finance_routes.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: owner
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/cashflow/scenario",
            json={
                "expense_date": "2026-11-02",
                "amount_minor": 1000,
                "currency": "EUR",
                "installments": 2,
                "fx_rate": "4.25",
                "fee_pln_minor": 100,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["scenario_minimum"]["projected_balance_pln"] == 9775
        assert body["installments_outside_forecast"] == 1
        assert body["excluded_obligation_reasons"] == ["recurring_amount_unknown"]
        invalid = await client.post(
            "/cashflow/scenario",
            json={
                "expense_date": "2026-11-02",
                "amount_minor": 1000,
                "currency": "PLN",
                "fx_rate": "4.25",
            },
        )
        assert invalid.status_code == 422
        excessive_precision = await client.post(
            "/cashflow/scenario",
            json={"expense_date": "2026-11-02", "amount_minor": 1000,
                  "currency": "EUR", "fx_rate": "4.1234567"},
        )
        assert excessive_precision.status_code == 422
    forecast.assert_awaited_once_with(db, owner.id)
    assert db.mock_calls == []


async def test_reference_rate_uses_provider_date_and_closes_client(monkeypatch):
    from app.finance import router as finance_routes
    from app.finance.nbp_rates import NbpRate

    provider = SimpleNamespace(
        get_rate=AsyncMock(
            return_value=NbpRate(
                rate=4.25, effective_date=date(2026, 11, 30), source="nbp_previous_business_day"
            )
        ),
        close=AsyncMock(),
    )
    monkeypatch.setattr(finance_routes, "NbpRateProvider", lambda: provider)
    monkeypatch.setattr(finance_routes, "_local_today", lambda: date(2026, 12, 1))
    app = FastAPI()
    app.include_router(finance_routes.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/cashflow/reference-rate/EUR")
        assert response.status_code == 200
        assert response.json() == {
            "currency": "EUR",
            "rate": "4.25",
            "effective_date": "2026-11-30",
            "source": "nbp_previous_business_day",
        }
        provider.get_rate.return_value = None
        assert (await client.get("/cashflow/reference-rate/USD")).status_code == 503
    assert provider.close.await_count == 2
