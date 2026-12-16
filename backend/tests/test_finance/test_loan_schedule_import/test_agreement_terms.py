import hashlib
from datetime import UTC, datetime

import pytest

from app.documents import service as documents
from app.documents.models import Document
from app.finance.loan_terms import agreement_terms, parse_agreement
from tests.test_finance.test_bank_imports.factories import text_pdf_bytes

TITLE = "Aneks nr 2 do umowy kredytu"
RATE = "1. Oprocentowanie kredytu jest stałe i wynosi 7,25% w skali roku."
FEE = "2. Prowizja za nadpłatę wynosi 0 zł."


@pytest.mark.parametrize("heading", [TITLE, "UMOWA O KREDYT", "Umowa pożyczki"])
def test_explicit_terms(heading: str) -> None:
    result = parse_agreement((heading, RATE, FEE))
    assert (result.rate_bps, result.fee, result.effective_date) == (725, 0, None)
    assert heading not in result.model_dump_json()


def test_no_precedence_or_guessing() -> None:
    assert parse_agreement(("Oferta", RATE, FEE)).status == "unavailable"
    result = parse_agreement((TITLE, RATE, RATE.replace("7,25", "8"), FEE))
    assert result.rate_conflict and result.rate_bps is None and result.fee == 0
    result = parse_agreement((TITLE, RATE, "przez pierwszy rok", FEE.replace("0 zł", "2%")))
    assert result.rate_conflict and result.fee_conflict
    assert result.rate_bps is result.fee is None


@pytest.mark.integration
async def test_selected_original_only(db_session, owner, other_owner, tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    content = text_pdf_bytes(f"{TITLE}\n{RATE}\n{FEE}")
    digest = hashlib.sha256(content).hexdigest()
    relative = documents._storage_path(digest)
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    doc = Document(
        user_id=owner.id,
        filename="test.pdf",
        original_name="test.pdf",
        mime_type="application/pdf",
        sha256_hash=digest,
        size_bytes=len(content),
        storage_path=relative,
        status="done",
    )
    db_session.add(doc)
    await db_session.flush()
    result = await agreement_terms(db_session, owner.id, doc.id)
    assert (result.rate_bps, result.fee) == (725, 0)
    assert (await agreement_terms(db_session, other_owner.id, doc.id)).status == "unavailable"
    doc.archived_at = datetime.now(UTC)
    await db_session.flush()
    assert (await agreement_terms(db_session, owner.id, doc.id)).status == "unavailable"
    doc.archived_at = None
    await db_session.flush()
    path.write_bytes(content + b"x")
    assert (await agreement_terms(db_session, owner.id, doc.id)).status == "unavailable"


def test_real_text_pdf() -> None:
    from app.finance.imports.pdf_text import configured_pdf_limits, extract_pdf_pages

    pages = extract_pdf_pages(text_pdf_bytes(f"{TITLE}\n{RATE}\n{FEE}"), configured_pdf_limits())
    result = parse_agreement(pages)
    assert (result.rate_bps, result.fee) == (725, 0)
