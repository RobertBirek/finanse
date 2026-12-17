import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.documents import service
from app.documents.models import Document
from app.finance.loan_documents import Confirmation, identify, linked, reference_key, review, unlink
from app.finance.loan_schedule_commands import activate_schedule
from app.finance.loan_schedule_preview import prepare_schedule_preview
from app.finance.loan_schedule_schemas import ScheduleActivateRequest
from tests.test_finance.test_bank_imports.factories import text_pdf_bytes
from tests.test_finance.test_loan_schedule_import.activation_fixtures import schedule_case
from tests.test_finance.test_loan_schedule_import.factories import legacy_loan


@pytest.mark.parametrize(
    ("title", "ordinal"),
    [
        ("Umowa o kredyt nr SYNTHETIC-001", 0),
        ("Aneks nr II do umowy kredytu nr SYNTHETIC-001", None),
        ("Aneks nr 10 do umowy kredytu nr SYNTHETIC-001", 10),
        ("Aneks do umowy pożyczki\nNumer umowy: SYNTHETIC-001", None),
    ],
)
def test_identification(title, ordinal):
    assert identify((title,)) == (ordinal, reference_key("synthetic-001"))


@pytest.mark.parametrize(
    "title",
    [
        "Oferta",
        "Aneks nr 1 do umowy kredytu\nAneks nr 2 do umowy kredytu",
        "Umowa kredytu nr ABC-1\nNumer umowy: ABC-2",
    ],
)
def test_conflicting_headings(title):
    with pytest.raises(ValueError):
        identify((title,))


def test_explicit_decision_required():
    with pytest.raises(ValidationError):
        Confirmation.model_validate(
            {"loan_id": uuid4(), "fingerprint": "a" * 64, "confirmed": False}
        )


async def make_doc(db, owner, tmp_path, title):
    content = text_pdf_bytes(title)
    digest = hashlib.sha256(content).hexdigest()
    relative = service._storage_path(digest)
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    doc = Document(
        user_id=owner,
        filename="sample.pdf",
        original_name="sample.pdf",
        mime_type="application/pdf",
        sha256_hash=digest,
        size_bytes=len(content),
        storage_path=relative,
        status="done",
    )
    db.add(doc)
    await db.flush()
    return doc


@pytest.mark.integration
async def test_manual_anchor_order_isolation_and_detach(
    db_session, owner, other_owner, tmp_path, monkeypatch
):
    monkeypatch.setattr(service, "UPLOAD_DIR", tmp_path)
    db = db_session
    loan, _, _ = await legacy_loan(db, owner.id)
    foreign, _, _ = await legacy_loan(db, other_owner.id)
    for count, title in enumerate(
        [
            "Umowa kredytu nr ABC-1",
            "Aneks nr 10 do umowy kredytu nr ABC-1",
            "Aneks nr 2 do umowy kredytu nr ABC-1",
        ]
    ):
        doc = await make_doc(db, owner.id, tmp_path, title)
        proposal = await review(db, owner.id, doc.id)
        assert proposal.suggested_id == (loan.id if count else None)
        assert len(await linked(db, owner.id)) == count
        decision = Confirmation(loan_id=loan.id, fingerprint=proposal.fingerprint, confirmed=True)
        with pytest.raises(LookupError):
            await review(db, other_owner.id, doc.id, decision)
        with pytest.raises((ValueError, LookupError)):
            await review(db, owner.id, doc.id, decision.model_copy(update={"loan_id": foreign.id}))
        with pytest.raises(ValueError):
            await review(
                db, owner.id, doc.id, decision.model_copy(update={"fingerprint": "0" * 64})
            )
        await review(db, owner.id, doc.id, decision)
        await review(db, owner.id, doc.id, decision)
    result = await linked(db, owner.id)
    assert [f.ordinal for f in result] == [0, 2, 10]
    assert not await linked(db, other_owner.id)
    with pytest.raises(LookupError):
        await unlink(db, other_owner.id, result[1].id)
    doc.archived_at = datetime.now(UTC)
    await db.flush()
    assert not (await linked(db, owner.id))[1].available
    await unlink(db, owner.id, result[1].id)
    await db.flush()
    assert len(await linked(db, owner.id)) == 2
    assert (tmp_path / doc.storage_path).is_file()


@pytest.mark.integration
async def test_match_active_schedule(db_session, owner, tmp_path, monkeypatch):
    db = db_session
    case = await schedule_case(db, owner.id, tmp_path, monkeypatch)
    preview = await prepare_schedule_preview(db, owner.id, case.batch.id, case.request)
    await activate_schedule(
        db,
        owner.id,
        case.batch.id,
        ScheduleActivateRequest(preview_id=preview.id, request_hash=preview.request_hash),
        "link-agreement-schedule",
    )
    doc = await make_doc(db, owner.id, tmp_path, "Umowa kredytu nr SYNTHETIC-001")
    proposal = await review(db, owner.id, doc.id)
    assert proposal.reason == "schedule" and proposal.suggested_id == case.loan.id
    assert "SYNTHETIC" not in proposal.model_dump_json()
    case.batch.archived_at = datetime.now(UTC)
    await db.flush()
    assert (await review(db, owner.id, doc.id)).suggested_id is None
    with pytest.raises(ValueError):
        await review(
            db,
            owner.id,
            doc.id,
            Confirmation(loan_id=case.loan.id, fingerprint=proposal.fingerprint, confirmed=True),
        )
    assert not await linked(db, owner.id)


async def test_routes_require_session_and_explicit_confirmation():
    from types import SimpleNamespace

    from fastapi import FastAPI, HTTPException
    from httpx import ASGITransport, AsyncClient

    from app.database import get_db
    from app.finance.loan_router import router
    from app.identity.router import get_current_user

    def deny():
        raise HTTPException(401)

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: object()
    app.dependency_overrides[get_current_user] = deny
    doc = uuid4()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/loans/documents/"
    ) as client:
        assert (await client.get("links")).status_code == 401
        assert (await client.get(f"{doc}/match")).status_code == 401
        assert (await client.delete(f"links/{doc}")).status_code == 401
        assert (await client.put(f"{doc}/link", json={})).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
        assert (
            await client.put(f"{doc}/link", json={"loan_id": str(uuid4()), "fingerprint": "a" * 64})
        ).status_code == 422
