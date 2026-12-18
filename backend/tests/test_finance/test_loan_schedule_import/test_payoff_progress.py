from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.finance import payoff_progress as tracker
from app.finance.models import LoanAgreement, PayoffPlan, PayoffTarget
from app.finance.monthly_payoff import MonthlyRequest
from app.finance.payoff_preparation import prepare
from tests.test_finance.test_loan_schedule_import.factories import (
    financial_history_snapshot,
    legacy_loan,
    schedule_version,
)
from tests.test_finance.test_payoff_preparation import TODAY, portfolio


def test_progress_caps_each_target_and_keeps_fees_separate():
    loan = LoanAgreement(
        id=uuid4(), name="Loan", is_active=True, active_schedule_revision_id=uuid4()
    )
    plan = PayoffPlan(
        id=uuid4(), version=1, strategy="snowball", start_month=TODAY, archived_on=None
    )
    rows = [
        (
            PayoffTarget(
                id=uuid4(),
                month=date(2027, i, 1),
                principal=500,
                fee=50,
                confirmed=value,
                revision_id=loan.active_schedule_revision_id,
            ),
            loan,
        )
        for i, value in enumerate([800, 0, 200, 0], 1)
    ]
    result = tracker.summarize(plan, rows, date(2027, 3, 7))
    assert result.planned == 2000 and result.credited == 700
    assert [g.status for g in result.goals] == ["done", "missed", "partial", "future"]
    plan.archived_on = date(2027, 3, 7)
    assert tracker.summarize(plan, rows, date(2028, 1, 1)).goals == result.goals
    loan.is_active = False
    assert all(g.changed for g in tracker.summarize(plan, rows, TODAY).goals)


def test_confirmations_are_strict_and_do_not_accept_ledger_fields():
    for invalid in [
        {"confirmed": False},
        {"confirmed": -1},
        {"confirmed": 1.5},
        {"confirmed": 1, "user_id": str(uuid4())},
        {"confirmed": 1, "transaction_id": str(uuid4())},
    ]:
        with pytest.raises(ValidationError):
            tracker.Confirmation(version=1, **invalid)


@pytest.mark.integration
async def test_progress_lifecycle_isolation_stale_and_no_bookings(
    db_session, owner, other_owner, monkeypatch
):
    loan, _, receipt = await legacy_loan(db_session, owner.id)
    revision = await schedule_version(db_session, owner.id, loan, receipt, bank=True)
    before = await financial_history_snapshot(db_session)
    details, forecast = portfolio()
    for entry in forecast.loan_installments:
        if entry.loan_id == details[0].id:
            entry.loan_id = loan.id
    details[0].id = loan.id
    details[0].active_schedule_revision_id = revision.id
    monkeypatch.setattr(tracker.loans, "planning_details", AsyncMock(return_value=details))
    monkeypatch.setattr(tracker, "get_planning_forecast", AsyncMock(return_value=forecast))
    scenario = MonthlyRequest.model_validate(
        {
            "start_month": "2026-12",
            "budget": 24000,
            "reserve": 0,
            "monthly_expenses": 0,
            "confirmed": True,
            "preparation": prepare(owner.id, details, forecast, TODAY).token,
            "loans": [
                {"principal": 20203, "months": 2, "fee": 0, "rate_bps": rate} for rate in (1200, 0)
            ],
        }
    )
    preview, _ = await tracker.preview(db_session, owner.id, scenario, TODAY, forecast)
    assert preview.preview_key and [p.loan for p in preview.payments] == [0]
    request = tracker.SaveRequest(
        request_id=uuid4(), scenario=scenario, preview_key=preview.preview_key
    )
    forecast.days[1].projected_balance_pln += 1
    with pytest.raises(tracker.PlanConflict):
        await tracker.save(db_session, owner.id, request, TODAY)
    forecast.days[1].projected_balance_pln -= 1
    pid = await tracker.save(db_session, owner.id, request, TODAY)
    assert await tracker.save(db_session, owner.id, request, TODAY) == pid
    with pytest.raises(tracker.PlanConflict):
        await tracker.save(
            db_session, owner.id, request.model_copy(update={"request_id": uuid4()}), TODAY
        )
    (plan,) = await tracker.history(db_session, owner.id, TODAY)
    (goal,) = plan.goals
    assert goal.status == "future" and plan.credited == 0
    assert not await tracker.history(db_session, other_owner.id, TODAY)
    edit = tracker.Confirmation(version=1, confirmed=300)
    due = goal.month
    with pytest.raises(LookupError):
        await tracker.change(db_session, other_owner.id, pid, edit, due, goal.id)
    with pytest.raises(tracker.PlanConflict):
        await tracker.change(db_session, owner.id, pid, edit, TODAY, goal.id)
    await tracker.change(db_session, owner.id, pid, edit, due, goal.id)
    with pytest.raises(tracker.PlanConflict):
        await tracker.change(db_session, owner.id, pid, edit, due, goal.id)
    assert (await tracker.history(db_session, owner.id, due))[0].credited == 300
    await tracker.change(
        db_session, owner.id, pid, tracker.Confirmation(version=2, confirmed=0), due, goal.id
    )
    await tracker.change(db_session, owner.id, pid, tracker.PlanVersion(version=3), due)
    (archived,) = await tracker.history(db_session, owner.id, due)
    assert archived.archived and archived.credited == 0
    with pytest.raises(tracker.PlanConflict):
        await tracker.change(
            db_session, owner.id, pid, tracker.Confirmation(version=4, confirmed=1), due, goal.id
        )
    assert await financial_history_snapshot(db_session) == before
