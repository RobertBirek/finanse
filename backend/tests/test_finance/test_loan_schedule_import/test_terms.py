from datetime import date
from uuid import uuid4

import pytest

from app.finance.loan_terms import parse_terms, schedule_terms
from tests.test_finance.test_loan_schedule_import.test_parser import (
    HEADER,
    ROW1,
    ROW2,
    ROW3,
    source,
)

EFFECTIVE = date(2026, 11, 1)
RATE = "Oprocentowanie stałe w skali roku: 7,25 %"
FEE = "Prowizja za każdą nadpłatę: 15,50 PLN"
TEXT = f"{RATE}\n{FEE}\n" + HEADER + ROW1 + ROW2 + ROW3 + "Strona 1 z 1"


def test_terms_from_real_pdf_do_not_expose_original() -> None:
    pages = source(TEXT, pdf=True).pages
    assert pages
    terms = parse_terms(pages, EFFECTIVE)
    assert (terms.rate_bps, terms.fee) == (725, 1550)
    assert "SYNTHETIC" not in terms.model_dump_json()


@pytest.mark.parametrize(
    "line",
    [
        "RRSO: 8,25%",
        "Oprocentowanie zmienne: 8%",
        "Oprocentowanie stałe roczne: 5% do 2027",
        "Prowizja za nadpłatę: 1%",
        RATE + "\ndo dnia 2027-01-01",
        FEE + "\npo 3 latach",
        "Prowizja za nadpłatę: 0 zł po 3 latach",
        "",
    ],
)
def test_no_guesses(line: str) -> None:
    terms = parse_terms((line,), EFFECTIVE)
    assert terms.rate_bps is None and terms.fee is None


def test_conflicts_are_per_field_and_explicit_zero_is_preserved() -> None:
    result = parse_terms((RATE, RATE.replace("7,25", "9"), "Prowizja za nadpłatę: 0 zł"), EFFECTIVE)
    assert result.rate_conflict and result.rate_bps is None and result.fee == 0
    result = parse_terms((RATE, RATE, FEE, FEE.replace("15,50", "2")), EFFECTIVE)
    assert result.rate_bps == 725 and result.fee_conflict and result.fee is None


@pytest.mark.integration
async def test_active_pdf_only_for_owner(db_session, owner, other_owner, tmp_path, monkeypatch):
    from app.finance.loan_schedule_commands import activate_schedule
    from app.finance.loan_schedule_preview import prepare_schedule_preview
    from app.finance.loan_schedule_schemas import ScheduleActivateRequest
    from tests.test_finance.test_loan_schedule_import.activation_fixtures import schedule_case

    case = await schedule_case(db_session, owner.id, tmp_path, monkeypatch, pdf_text=TEXT)
    preview = await prepare_schedule_preview(db_session, owner.id, case.batch.id, case.request)
    result = await activate_schedule(
        db_session,
        owner.id,
        case.batch.id,
        ScheduleActivateRequest(preview_id=preview.id, request_hash=preview.request_hash),
        "activate-terms-once",
    )
    args = (case.loan.id, result.revision_id)
    terms = await schedule_terms(db_session, owner.id, *args)
    assert (terms.rate_bps, terms.fee) == (725, 1550)
    assert (await schedule_terms(db_session, other_owner.id, *args)).status == "stale"
    assert (await schedule_terms(db_session, owner.id, case.loan.id, uuid4())).status == "stale"
    case.source.current_revision_id = None
    await db_session.flush()
    assert (await schedule_terms(db_session, owner.id, *args)).status == "stale"


@pytest.mark.asyncio
async def test_terms_endpoint_scopes_request_and_disables_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from fastapi import FastAPI, HTTPException
    from httpx import ASGITransport, AsyncClient

    from app.database import get_db
    from app.finance import loan_router
    from app.identity.router import get_current_user

    app = FastAPI()
    app.include_router(loan_router.router)
    db = object()
    user = SimpleNamespace(id=uuid4())
    loan, revision = uuid4(), uuid4()
    lookup = AsyncMock(return_value=parse_terms((RATE, FEE), EFFECTIVE))
    monkeypatch.setattr(loan_router, "schedule_terms", lookup)

    def deny() -> None:
        raise HTTPException(401)

    app.dependency_overrides[get_current_user] = deny
    app.dependency_overrides[get_db] = lambda: db
    path = f"/loans/{loan}/schedule/{revision}/terms"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(path)).status_code == 401
        lookup.assert_not_awaited()
        app.dependency_overrides[get_current_user] = lambda: user
        response = await client.get(path)
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["fee"] == 1550
        lookup.assert_awaited_once_with(db, user.id, loan, revision)

        document_id = uuid4()
        path = f"/loans/documents/{document_id}/terms"
        read = AsyncMock(return_value=parse_terms((RATE, FEE), None))
        monkeypatch.setattr(loan_router, "agreement_terms", read)
        app.dependency_overrides[get_current_user] = deny
        assert (await client.get(path)).status_code == 401
        read.assert_not_awaited()
        app.dependency_overrides[get_current_user] = lambda: user
        response = await client.get(path)
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["rate_bps"] == 725
        read.assert_awaited_once_with(db, user.id, document_id)
