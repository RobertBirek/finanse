"""One owner-confirmed link per original. Annex numbers are not effective dates."""

import hashlib
import re
import uuid
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import log_event
from app.documents.models import Document
from app.finance.document_guards import lock_document_mutations
from app.finance.imports.errors import ImportError
from app.finance.imports.models import ImportBatch, ImportRevision, ImportSource
from app.finance.imports.storage import read_owned_pdf
from app.finance.loan_schedule_models import LoanScheduleRevision
from app.finance.models import LoanAgreement, LoanDocumentLink

AGREEMENT_HEADER = re.compile(
    r"(?:(aneks)(?: (?:(?:nr\.? |numer )([^ ]+)|([0-9]{1,9})))? do umowy|umowa) "
    r"(?:o )?(?:kredyt(?:u|owa|owej)?|pożyczk[ię])\b(.*)"
)
_REFERENCE = re.compile(r"(?:nr\.?|numer)\s*:?\s+([\w./-]+)(?: z dnia .+)?")
_SEPARATE = re.compile(r"numer umowy(?: kredytu| pożyczki)?\s*:?\s+([\w./-]+)")


def reference_key(value: str) -> str:
    return hashlib.sha256(value.strip().casefold().encode()).hexdigest()


def identify(pages: tuple[str, ...]) -> tuple[int | None, str | None]:
    headers: set[int | None] = set()
    refs: set[str] = set()
    for page in pages:
        for raw in page.splitlines():
            line = " ".join(raw.casefold().split())
            match = AGREEMENT_HEADER.fullmatch(line)
            if match:
                label = match[2] or match[3] or ""
                ordinal = int(label) if re.fullmatch(r"[0-9]{1,9}", label) else None
                headers.add((ordinal or None) if match[1] else 0)
                number = _REFERENCE.fullmatch(match[4].strip())
            else:
                number = _SEPARATE.fullmatch(line)
            if number and re.search(r"[0-9]", number[1]):
                refs.add(reference_key(number[1]))
    if len(headers) != 1 or len(refs) > 1:
        raise ValueError("Brak jednoznacznego nagłówka umowy lub aneksu.")
    return headers.pop(), next(iter(refs), None)


class Proposal(BaseModel):
    ordinal: int | None
    suggested_id: uuid.UUID | None
    reason: Literal["schedule", "confirmed", "manual", "ambiguous"]
    fingerprint: str


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    loan_id: uuid.UUID
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: Literal[True]


class LinkedDocument(BaseModel):
    id: uuid.UUID
    loan_id: uuid.UUID
    document_id: uuid.UUID
    name: str
    ordinal: int | None
    available: bool


async def linked(db: AsyncSession, owner: uuid.UUID) -> list[LinkedDocument]:
    rows = await db.execute(
        select(LoanDocumentLink, Document)
        .join(Document, Document.id == LoanDocumentLink.document_id)
        .join(LoanAgreement, LoanAgreement.id == LoanDocumentLink.loan_id)
        .where(
            LoanDocumentLink.user_id == owner,
            Document.user_id == owner,
            LoanAgreement.user_id == owner,
        )
        .order_by(
            LoanDocumentLink.loan_id,
            LoanDocumentLink.ordinal.asc().nulls_last(),
            LoanDocumentLink.id,
        )
    )
    return [
        LinkedDocument(
            id=link.id,
            loan_id=link.loan_id,
            document_id=doc.id,
            name=doc.original_name,
            ordinal=link.ordinal,
            available=doc.archived_at is None
            and doc.status == "done"
            and doc.sha256_hash == link.source_sha256,
        )
        for link, doc in rows
    ]


async def references(db: AsyncSession, owner: uuid.UUID) -> dict[uuid.UUID, set[str]]:
    newer = aliased(ImportRevision)
    rows = await db.execute(
        select(LoanAgreement.id, ImportSource.account_reference)
        .select_from(LoanAgreement)
        .join(
            LoanScheduleRevision,
            LoanScheduleRevision.id == LoanAgreement.active_schedule_revision_id,
        )
        .join(ImportRevision, ImportRevision.id == LoanScheduleRevision.source_revision_id)
        .join(ImportSource, ImportSource.id == ImportRevision.source_id)
        .join(ImportBatch, ImportBatch.id == ImportSource.batch_id)
        .join(Document, Document.id == ImportSource.document_id)
        .where(
            LoanAgreement.user_id == owner,
            LoanAgreement.is_active.is_(True),
            LoanScheduleRevision.user_id == owner,
            LoanScheduleRevision.loan_id == LoanAgreement.id,
            LoanScheduleRevision.state == "active",
            LoanScheduleRevision.kind == "bank_import",
            ImportRevision.user_id == owner,
            ImportRevision.error_code.is_(None),
            ~select(newer.id)
            .where(
                newer.user_id == owner,
                newer.source_id == ImportSource.id,
                newer.number > ImportRevision.number,
            )
            .exists(),
            ImportSource.user_id == owner,
            ImportSource.kind == "loan_schedule",
            ImportSource.current_revision_id == ImportRevision.id,
            ImportSource.validation_state == "passed",
            ImportSource.processing_state == "ready",
            ImportBatch.user_id == owner,
            ImportBatch.archived_at.is_(None),
            Document.user_id == owner,
            Document.archived_at.is_(None),
            Document.sha256_hash == ImportRevision.source_sha256,
        )
    )
    result: dict[uuid.UUID, set[str]] = defaultdict(set)
    for loan, ref in rows:
        if ref:
            result[loan].add(reference_key(ref))
    return result


async def review(
    db: AsyncSession,
    owner: uuid.UUID,
    document_id: uuid.UUID,
    confirmation: Confirmation | None = None,
) -> Proposal:
    try:
        data = await read_owned_pdf(db, owner, document_id)
    except ImportError as exc:
        raise ValueError("Nie można odczytać oryginału PDF.") from exc
    if not data or not data.pages:
        raise LookupError("Dokument niedostępny.")
    ordinal, key = identify(data.pages)
    if confirmation:
        await lock_document_mutations(db, owner)
        current = await db.scalar(
            select(Document.id)
            .where(
                Document.id == document_id,
                Document.user_id == owner,
                Document.archived_at.is_(None),
                Document.status == "done",
                Document.sha256_hash == data.sha256,
            )
            .with_for_update()
        )
        if not current:
            raise LookupError("Dokument niedostępny.")
    schedules = await references(db, owner)
    known: dict[uuid.UUID, set[str]] = defaultdict(set)
    rows = await db.execute(
        select(
            LoanDocumentLink,
            LoanAgreement.is_active,
            (
                Document.archived_at.is_(None)
                & (Document.status == "done")
                & (Document.sha256_hash == LoanDocumentLink.source_sha256)
            ).label("available"),
        )
        .join(LoanAgreement, LoanAgreement.id == LoanDocumentLink.loan_id)
        .join(Document, Document.id == LoanDocumentLink.document_id)
        .where(
            LoanDocumentLink.user_id == owner,
            LoanAgreement.user_id == owner,
            Document.user_id == owner,
        )
    )
    for link, active, available in rows:
        if link.document_id == document_id:
            if (
                confirmation
                and link.loan_id == confirmation.loan_id
                and link.source_sha256 == data.sha256
            ):
                return Proposal(
                    ordinal=ordinal,
                    suggested_id=link.loan_id,
                    reason="confirmed",
                    fingerprint=confirmation.fingerprint,
                )
            raise ValueError("Dokument jest już przypisany. Odśwież listę.")
        if active and available and link.reference_key:
            known[link.loan_id].add(link.reference_key)
    matches = {
        loan
        for loan in schedules.keys() | known.keys()
        if key and (schedules.get(loan, set()) | known.get(loan, set())) == {key}
    }
    target = next(iter(matches)) if len(matches) == 1 else None
    fingerprint = hashlib.sha256(
        f"{owner}:{document_id}:{data.sha256}:{ordinal}:{sorted(matches)}".encode()
    ).hexdigest()
    proposal = Proposal(
        ordinal=ordinal,
        suggested_id=target,
        fingerprint=fingerprint,
        reason=("schedule" if key in schedules.get(target, set()) else "confirmed")
        if target
        else ("ambiguous" if matches else "manual"),
    )
    if not confirmation:
        return proposal
    loan_id = confirmation.loan_id
    if fingerprint != confirmation.fingerprint or (matches and loan_id not in matches):
        raise ValueError("Dopasowanie uległo zmianie lub dotyczy innego kredytu.")
    if (
        key
        and (existing := schedules.get(loan_id, set()) | known.get(loan_id, set()))
        and existing != {key}
    ):
        raise ValueError("Numer umowy jest sprzeczny z przypisanymi dokumentami lub harmonogramem.")
    if not await db.scalar(
        select(LoanAgreement.id)
        .where(
            LoanAgreement.user_id == owner,
            LoanAgreement.id == loan_id,
            LoanAgreement.is_active.is_(True),
        )
        .with_for_update()
    ):
        raise LookupError("Kredyt niedostępny.")
    record = LoanDocumentLink(
        user_id=owner,
        loan_id=loan_id,
        document_id=document_id,
        source_sha256=data.sha256,
        ordinal=ordinal,
        reference_key=key,
    )
    db.add(record)
    await db.flush()
    await log_event(
        db,
        owner,
        "loan_document_link",
        str(record.id),
        "link",
        new_state={"loan_id": str(loan_id), "document_id": str(document_id)},
    )
    return proposal


async def unlink(db: AsyncSession, owner: uuid.UUID, link_id: uuid.UUID) -> None:
    await lock_document_mutations(db, owner)
    record = await db.scalar(
        select(LoanDocumentLink)
        .where(LoanDocumentLink.id == link_id, LoanDocumentLink.user_id == owner)
        .with_for_update()
    )
    if not record:
        raise LookupError("Powiązanie niedostępne.")
    await log_event(
        db,
        owner,
        "loan_document_link",
        str(record.id),
        "unlink",
        old_state={"loan_id": str(record.loan_id), "document_id": str(record.document_id)},
    )
    await db.delete(record)
