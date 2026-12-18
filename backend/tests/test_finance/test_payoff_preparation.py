from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.finance import loan_router, loans, service
from app.finance.cashflow_schemas import CashflowForecastResponse, ForecastInstallment
from app.finance.loan_schemas import LoanCreate, LoanDetailResponse
from app.finance.overpayment_options import schedule_options
from app.finance.payoff_preparation import prepare
from app.finance.schemas import AccountCreate
from app.identity.router import get_current_user
from tests.test_finance.test_monthly_payoff import FLAT
from tests.test_finance.test_overpayment_liquidity import TODAY, forecast
from tests.test_finance.test_overpayment_options import imported_plan


def portfolio() -> tuple[list[LoanDetailResponse], CashflowForecastResponse]:
    projection = forecast(changes=FLAT)
    details = []
    for name in ("A", "B"):
        loan, rows, members = imported_plan()
        first = rows[0]
        first.due_date = members[first.id].due_date = date(2026, 12, 10)
        first.paid_pln = first.total_pln
        first.remaining_pln = 0
        first.payment_status = "paid"
        options = schedule_options(loan, rows, members, TODAY, include_paid_month=True)
        assert options[0].due_date == first.due_date
        assert schedule_options(loan, rows, members, TODAY) == options[1:]
        details.append(
            LoanDetailResponse(
                id=loan.id,
                name=name,
                account_id=uuid4(),
                payment_account_id=uuid4(),
                is_active=True,
                ledger_balance_pln=0,
                planned_principal_pln=30203,
                planned_interest_pln=360,
                planned_fees_pln=30,
                total_planned_pln=30593,
                paid_pln=10130,
                remaining_pln=20463,
                installments=rows,
                overpayment_options=options,
                active_schedule_revision_id=loan.active_schedule_revision_id,
            )
        )
        for row in rows[1:]:
            projection.loan_installments.append(
                ForecastInstallment(
                    loan_id=loan.id,
                    loan_name=name,
                    installment_id=row.id,
                    due_date=row.due_date,
                    remaining_pln=row.remaining_pln,
                    status="included",
                )
            )
    return details, projection


def test_snapshot_bound_to_owner_and_forecast() -> None:
    owner = uuid4()
    details, projection = portfolio()
    result = prepare(owner, details, projection, TODAY)
    assert result.token and [r.checked for r in result.loans] == [2, 2]
    assert result.loans[0].option and result.loans[0].option.principal_pln == 20203
    assert prepare(uuid4(), details, projection, TODAY).token != result.token
    projection.days[-1].projected_balance_pln -= 1
    assert prepare(owner, details, projection, TODAY).token != result.token
    details[0].is_active = False
    assert prepare(owner, details, projection, TODAY).issue == "incomplete"
    projection.loan_installments = projection.loan_installments[2:]
    assert prepare(owner, details, projection, TODAY).issue == "few"


def test_reconcile_dates_amounts_duplicates_and_payment_state() -> None:
    for problem in (
        "date",
        "amount",
        "missing",
        "extra",
        "duplicate",
        "account",
        "partial",
        "unpaid",
        "advance",
        "schedule",
    ):
        details, projection = portfolio()
        row = projection.loan_installments[0]
        expected = problem
        if problem == "duplicate":
            row.status = "possible_duplicate"
        elif problem == "account":
            row.status = "account_unavailable"
        elif problem == "partial":
            details[0].installments[0].payment_status = "partial"
        elif problem == "unpaid":
            details[0].installments[0].payment_status = "unpaid"
        elif problem == "advance":
            details[0].installments[-1].payment_status = "paid"
        elif problem == "schedule":
            details[0].active_schedule_revision_id = None
        else:
            expected = "forecast"
            if problem == "date":
                row.due_date = TODAY
            elif problem == "amount":
                row.remaining_pln += 1
            elif problem == "missing":
                projection.loan_installments.pop(0)
            else:
                projection.loan_installments.append(row)
        result = prepare(uuid4(), details, projection, TODAY)
        assert result.issue == "review" and result.token is None
        assert result.loans[0].issue == expected and result.loans[0].option is None


@pytest.mark.asyncio
async def test_prepare_and_recheck_before_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()
    app.include_router(loan_router.router)
    db = object()
    owner = uuid4()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=owner)
    details, projection = portfolio()
    read = AsyncMock(return_value=details)
    cashflow = AsyncMock(return_value=projection)
    monkeypatch.setattr(loan_router.loans, "planning_details", read)
    monkeypatch.setattr(loan_router, "get_planning_forecast", cashflow)
    monkeypatch.setattr(loan_router, "_local_today", lambda: TODAY)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/loans/strategies/prepare")
        assert response.headers["cache-control"] == "no-store"
        read.assert_awaited_once_with(db, owner, TODAY)
        cashflow.assert_awaited_once_with(db, owner, today=TODAY)
        token = response.json()["token"]
        assert token
        body = {
            "preparation": token,
            "start_month": "2026-12",
            "budget": 30000,
            "reserve": 0,
            "monthly_expenses": 0,
            "confirmed": True,
            "loans": [
                {"principal": 20203, "months": 2, "fee": 0, "rate_bps": 800} for _ in details
            ],
        }
        path = "/loans/strategies/monthly"
        assert (await client.post(path, json=body)).status_code == 200
        assert (await client.post(path, json={**body, "preparation": "0" * 64})).status_code == 409
        body["loans"][0]["principal"] += 1
        assert (await client.post(path, json=body)).status_code == 409
        body["loans"][0]["principal"] -= 1
        details[1].active_schedule_revision_id = uuid4()
        assert (await client.post(path, json=body)).status_code == 409


@pytest.mark.integration
@pytest.mark.asyncio
async def test_planning_details_only_reads_active_owner_contracts(db_session: AsyncSession) -> None:
    owner = uuid4()
    expected = []
    for user, active in ((owner, True), (uuid4(), True), (owner, False)):
        debt = await service.create_account(
            db_session, user, AccountCreate(name=str(uuid4()), type="credit")
        )
        payer = await service.create_account(
            db_session, user, AccountCreate(name=str(uuid4()), type="checking")
        )
        loan = await service.create_loan(
            db_session,
            user,
            LoanCreate(name="Test", account_id=debt.id, payment_account_id=payer.id),
        )
        if not active:
            loan.is_active = False
            await db_session.flush()
        elif user == owner:
            expected.append(loan.id)
    data = await loans.planning_details(db_session, owner, TODAY)
    assert [row.id for row in data] == expected
    assert prepare(owner, data, forecast(changes=FLAT), TODAY).loans[0].issue == "schedule"
    assert not db_session.new and not db_session.dirty and not db_session.deleted
