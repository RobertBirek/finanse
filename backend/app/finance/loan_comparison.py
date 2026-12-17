"""Read-only side-by-side evidence for two explicitly selected loan links."""

import re
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents.models import Document
from app.finance.imports.errors import ImportError
from app.finance.imports.storage import read_owned_pdf
from app.finance.loan_terms import Terms, normalize_clause, parse_agreement
from app.finance.models import LoanAgreement, LoanDocumentLink
from app.finance.overpayment import Amount


class DocumentTerms(Terms):
    link_id: uuid.UUID
    original_amount: Amount | None = None
    remaining_amount: Amount | None = None
    original_conflict: bool = False
    remaining_conflict: bool = False
    date_conflict: bool = False


_DATE = re.compile(
    r"(?:(?:umowa|aneks) (?:wchodzi w życie|obowiązuje) (?:od dnia|z dniem|od) |"
    r"data wejścia w życie: )([0-9]{2}\.[0-9]{2}\.[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})"
)
_MONEY = re.compile(r"([0-9]{1,12}|[0-9]{1,3}(?: [0-9]{3}){1,3})(?:[,.]([0-9]{1,2}))? (?:pln|zł)")


def _capital(lines: list[str], labels: tuple[str, ...]) -> tuple[int | None, bool]:
    values: set[int] = set()
    for line in lines:
        for label in labels:
            if not line.startswith(label):
                continue
            match = _MONEY.fullmatch(line.removeprefix(label).removeprefix(": "))
            if not line.startswith(label + ": ") or not match:
                return None, True
            values.add(int(match[1].replace(" ", "")) * 100 + int((match[2] or "").ljust(2, "0")))
    return (next(iter(values)), False) if len(values) == 1 else (None, bool(values))


def parse_document(link_id: uuid.UUID, pages: tuple[str, ...]) -> DocumentTerms:
    terms = DocumentTerms(link_id=link_id, **parse_agreement(pages).model_dump())
    if terms.status != "current":
        return terms
    lines: list[str] = []
    for page in pages:
        for raw in page.splitlines():
            line = normalize_clause(raw)
            if not line:
                continue
            if lines and line.startswith(
                (
                    "pod warunkiem ",
                    "jeżeli ",
                    "o ile ",
                    "z wyjątkiem ",
                    "w przypadku ",
                    "do dnia ",
                    "po spełnieniu ",
                )
            ):
                lines[-1] += " " + line
            else:
                lines.append(line)
    terms.original_amount, terms.original_conflict = _capital(
        lines, ("kwota kredytu", "kwota pożyczki")
    )
    terms.remaining_amount, terms.remaining_conflict = _capital(
        lines, ("pozostały kapitał", "kapitał pozostały do spłaty")
    )
    dates: set[date] = set()
    for line in lines:
        if not line.startswith(
            (
                "data wejścia w życie",
                "umowa wchodzi",
                "aneks wchodzi",
                "umowa obowiązuje",
                "aneks obowiązuje",
            )
        ):
            continue
        match = _DATE.fullmatch(line)
        if not match:
            terms.date_conflict = True
            continue
        try:
            dates.add(date.fromisoformat("-".join(reversed(match[1].split(".")))))
        except ValueError:
            terms.date_conflict = True
    terms.date_conflict |= len(dates) > 1
    if dates and not terms.date_conflict:
        terms.effective_date = next(iter(dates))
    return terms


async def compare_documents(
    db: AsyncSession, owner: uuid.UUID, loan_id: uuid.UUID, first: uuid.UUID, second: uuid.UUID
) -> list[DocumentTerms]:
    if first == second:
        return []
    query = (
        select(LoanDocumentLink.id, Document.id, LoanDocumentLink.source_sha256)
        .select_from(LoanDocumentLink)
        .join(Document, Document.id == LoanDocumentLink.document_id)
        .join(LoanAgreement, LoanAgreement.id == LoanDocumentLink.loan_id)
        .where(
            LoanDocumentLink.id.in_((first, second)),
            LoanDocumentLink.user_id == owner,
            LoanAgreement.id == loan_id,
            LoanAgreement.user_id == owner,
            LoanAgreement.is_active.is_(True),
            Document.user_id == owner,
            Document.archived_at.is_(None),
            Document.status == "done",
            Document.mime_type == "application/pdf",
            Document.sha256_hash == LoanDocumentLink.source_sha256,
        )
        .order_by(LoanDocumentLink.id)
    )
    rows = (await db.execute(query)).all()
    if len(rows) != 2:
        return []
    result = []
    for link_id, doc_id, digest in rows:
        try:
            data = await read_owned_pdf(db, owner, doc_id)
        except ImportError:
            return []
        if not data or data.sha256 != digest or not data.pages:
            return []
        result.append(parse_document(link_id, data.pages))
    if (await db.execute(query)).all() != rows:
        return []
    return sorted(result, key=lambda item: item.link_id != first)
