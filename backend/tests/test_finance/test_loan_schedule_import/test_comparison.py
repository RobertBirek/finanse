from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.documents import service
from app.finance.loan_comparison import compare_documents, parse_document
from app.finance.loan_documents import Confirmation, linked, review, unlink
from tests.test_finance.test_loan_schedule_import.factories import legacy_loan
from tests.test_finance.test_loan_schedule_import.test_document_links import make_doc

TITLE = "Umowa kredytu nr TEST-1"


def test_explicit_values():
    result = parse_document(
        uuid4(),
        (
            TITLE,
            "Kwota kredytu: 120 000 PLN",
            "Kapitał pozostały do spłaty: 10 005,03 zł",
            "Umowa wchodzi w życie z dniem 29.02.2024.",
            "Oprocentowanie stałe roczne: 7,25%",
            "Prowizja za nadpłatę: 0 PLN",
        ),
    )
    assert (result.original_amount, result.remaining_amount) == (12000000, 1000503)
    assert (result.rate_bps, result.fee) == (725, 0)
    assert result.effective_date == date(2024, 2, 29)
    assert "TEST-1" not in result.model_dump_json()


@pytest.mark.parametrize(
    "line",
    [
        "Umowa obowiązuje od 2026-04-31",
        "Umowa obowiązuje od 2026-03-01 pod warunkiem wpłaty",
        "Umowa obowiązuje od 2026-03-02",
    ],
)
def test_conflicts(line):
    result = parse_document(
        uuid4(),
        (
            TITLE,
            "Data wejścia w życie: 2026-03-01",
            line,
            "Kwota kredytu: 1 EUR",
            "Pozostały kapitał: 100 PLN",
            "Pozostały kapitał: 99 PLN",
        ),
    )
    assert result.date_conflict and result.remaining_conflict and result.original_conflict
    assert result.original_amount is result.remaining_amount is result.effective_date is None


def test_wrapped_conditions_are_not_unconditional():
    result = parse_document(
        uuid4(),
        (
            TITLE,
            "Data wejścia w życie: 2026-03-01",
            "pod warunkiem spłaty",
            "Kwota kredytu: 300 PLN",
            "jeżeli podpisano umowę",
        ),
    )
    assert result.date_conflict and result.original_conflict
    assert result.effective_date is result.original_amount is None


def test_no_guessing():
    for pages in [
        (TITLE, "Data zawarcia: 2026-01-01", "Saldo: 12 PLN"),
        ("Oferta", "Kwota kredytu: 100 PLN"),
    ]:
        result = parse_document(uuid4(), pages)
        assert result.effective_date is result.remaining_amount is result.original_amount is None


@pytest.mark.integration
async def test_pair_isolation(db_session, owner, other_owner, tmp_path, monkeypatch):
    monkeypatch.setattr(service, "UPLOAD_DIR", tmp_path)
    db = db_session
    loan, _, _ = await legacy_loan(db, owner.id)
    for title in [TITLE, "Aneks nr 1 do umowy kredytu nr TEST-1"]:
        doc = await make_doc(db, owner.id, tmp_path, title)
        proposal = await review(db, owner.id, doc.id)
        await review(
            db,
            owner.id,
            doc.id,
            Confirmation(loan_id=loan.id, fingerprint=proposal.fingerprint, confirmed=True),
        )
    a, b = await linked(db, owner.id)
    pair = (b.id, a.id)
    assert [t.link_id for t in await compare_documents(db, owner.id, loan.id, *pair)] == list(pair)
    assert not db.new and not db.dirty and not db.deleted
    assert not await compare_documents(db, other_owner.id, loan.id, *pair)
    assert not await compare_documents(db, owner.id, uuid4(), *pair)
    assert not await compare_documents(db, owner.id, loan.id, a.id, a.id)
    doc.archived_at = datetime.now(UTC)
    await db.flush()
    assert not await compare_documents(db, owner.id, loan.id, *pair)
    doc.archived_at = None
    await db.flush()
    await unlink(db, owner.id, a.id)
    assert not await compare_documents(db, owner.id, loan.id, *pair)
