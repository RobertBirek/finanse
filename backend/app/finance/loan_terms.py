"""Read-only, explicit PLN simulation hints from a selected bank schedule."""

import re
import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.finance.imports.errors import ImportError
from app.finance.imports.models import ImportRevision, ImportSource
from app.finance.imports.storage import read_import_input, read_owned_pdf
from app.finance.loan_schedule_models import LoanScheduleRevision
from app.finance.models import LoanAgreement
from app.finance.overpayment import Amount


class Terms(BaseModel):
    status: Literal["current", "stale", "unavailable"]
    effective_date: date | None = None
    rate_bps: Amount | None = None
    fee: Amount | None = None
    rate_conflict: bool = False
    fee_conflict: bool = False


RATE = re.compile(
    r"(?:oprocentowanie (?:nominalne )?(?:stałe (?:w skali roku|roczne)|roczne stałe)"
    r"|stałe oprocentowanie (?:nominalne )?(?:w skali roku|roczne)"
    r"|stała roczna stopa oprocentowania) ?: ?([0-9]{1,3}(?:[.,][0-9]{1,2})?) ?%"
)
FEE = re.compile(
    r"(?:stała )?(?:prowizja|opłata) za (?:każdą )?(?:nadpłatę(?: kredytu)?|wcześniejszą częściową spłatę kredytu)"
    r" ?: ?([0-9]{1,12}(?:[.,][0-9]{1,2})?) (?:zł|pln)"
)


def _amount(lines: list[str], pattern: re.Pattern[str]) -> tuple[int | None, bool]:
    values: set[int] = set()
    for line in lines:
        match = pattern.fullmatch(line)
        if not match:
            return None, True
        whole, _, part = match[1].replace(",", ".").partition(".")
        values.add(int(whole) * 100 + int(part.ljust(2, "0")))
    return (next(iter(values)), False) if len(values) == 1 else (None, bool(values))


def parse_terms(pages: tuple[str, ...], effective: date | None) -> Terms:
    rates, fees = [], []
    previous: list[str] | None = None
    for page in pages:
        for raw in page.splitlines():
            line = " ".join(raw.casefold().split())
            if not line:
                continue
            # PDF line wrapping can separate a condition from its quoted amount.
            if previous is not None and line.startswith(
                (
                    "do ",
                    "od dnia ",
                    "od daty ",
                    "po ",
                    "przez ",
                    "w okresie ",
                    "przy ",
                    "pod warunkiem ",
                    "dla ",
                    "jeżeli ",
                    "z wyjątkiem ",
                    "obowiązuje ",
                    "minimum ",
                    "maksymalnie ",
                    "min. ",
                    "max. ",
                    "w przypadku ",
                )
            ):
                previous.append(line)
            previous = None
            if "oprocentowan" in line or "stopa zmienna" in line:
                rates.append(line)
                previous = rates
            if ("prowizj" in line or "opłat" in line) and (
                "nadpłat" in line or "wcześniejsz" in line
            ):
                fees.append(line)
                previous = fees
    rate, rate_conflict = _amount(rates, RATE)
    fee, fee_conflict = _amount(fees, FEE)
    return Terms(
        status="current",
        effective_date=effective,
        rate_bps=rate,
        fee=fee,
        rate_conflict=rate_conflict,
        fee_conflict=fee_conflict,
    )


async def schedule_terms(
    db: AsyncSession, owner: uuid.UUID, loan_id: uuid.UUID, revision_id: uuid.UUID
) -> Terms:
    newer = aliased(ImportRevision)
    query = (
        select(
            ImportSource.id, ImportRevision.source_sha256, LoanScheduleRevision.bank_effective_date
        )
        .select_from(LoanAgreement)
        .join(
            LoanScheduleRevision,
            LoanScheduleRevision.id == LoanAgreement.active_schedule_revision_id,
        )
        .join(ImportRevision, ImportRevision.id == LoanScheduleRevision.source_revision_id)
        .join(ImportSource, ImportSource.id == ImportRevision.source_id)
        .where(
            LoanAgreement.user_id == owner,
            LoanAgreement.id == loan_id,
            LoanAgreement.is_active.is_(True),
            LoanScheduleRevision.id == revision_id,
            LoanScheduleRevision.loan_id == loan_id,
            LoanScheduleRevision.user_id == owner,
            LoanScheduleRevision.kind == "bank_import",
            LoanScheduleRevision.state == "active",
            ImportRevision.user_id == owner,
            ImportRevision.error_code.is_(None),
            ImportSource.user_id == owner,
            ImportSource.current_revision_id == ImportRevision.id,
            ImportSource.kind == "loan_schedule",
            ImportSource.currency == "PLN",
            ImportSource.processing_state == "ready",
            ImportSource.validation_state == "passed",
            ~select(newer.id)
            .where(
                newer.user_id == owner,
                newer.source_id == ImportSource.id,
                newer.number > ImportRevision.number,
            )
            .exists(),
        )
    )
    row = (await db.execute(query)).one_or_none()
    if row is None or row.bank_effective_date is None:
        return Terms(status="stale")
    try:
        data = await read_import_input(db, owner, row.id)
    except ImportError:
        return Terms(status="unavailable")
    if data.sha256 != row.source_sha256 or (await db.execute(query)).one_or_none() != row:
        return Terms(status="stale")
    if not data.pages or data.mime_type != "application/pdf":
        return Terms(status="unavailable")
    return parse_terms(data.pages, row.bank_effective_date)


_AGREEMENT = re.compile(
    r"^(?:aneks(?: nr [^ ]+)? do )?umow[ay] (?:o )?(?:kredyt(?:u|owa)?|pożyczk[ię])\b"
)
_CLAUSE = re.compile(r"^(?:§ ?\d+\.? |\d+[.)] )")
_FIXED = re.compile(
    r"oprocentowanie (?:kredytu |pożyczki )?jest stałe i wynosi "
    r"([0-9]{1,3}(?:[.,][0-9]{1,2})? ?%) (?:w skali roku|rocznie)"
)


def parse_agreement(pages: tuple[str, ...]) -> Terms:
    """Recognize standalone clauses only. Never infer precedence or an effective date."""
    lines = []
    for page in pages:
        for raw in page.splitlines():
            line = " ".join(raw.casefold().split())
            line = _CLAUSE.sub("", line).removesuffix(".")
            if match := _FIXED.fullmatch(line):
                line = f"oprocentowanie stałe roczne: {match[1]}"
            line = re.sub(r"^(.*? za (?:każdą )?nadpłatę(?: kredytu)?) wynosi ", r"\1: ", line)
            lines.append(line)
    if not any(_AGREEMENT.match(line) for line in lines):
        return Terms(status="unavailable")
    return parse_terms(("\n".join(lines),), None)


async def agreement_terms(db: AsyncSession, owner: uuid.UUID, document_id: uuid.UUID) -> Terms:
    try:
        data = await read_owned_pdf(db, owner, document_id)
    except ImportError:
        return Terms(status="unavailable")
    if not data or not data.pages:
        return Terms(status="unavailable")
    return parse_agreement(data.pages)
