"""Recognize the destination field in outgoing Velo account transfers."""

import datetime as dt
import hashlib
import re
import uuid
from typing import cast

from sqlalchemy import String, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import log_event
from app.finance.document_guards import lock_document_mutations
from app.finance.imports.contracts import StatementRow
from app.finance.imports.models import ImportDecision, ImportRecipientHint, ImportRow, ImportSource
from app.finance.imports.schemas import ImportDTO
from app.finance.models import Category

_ACCOUNT = re.compile(
    r"^Przelew wychodzący zewnętrzny Na rachunek: (?:PL ?)?"
    r"([0-9]{2}(?: [0-9]{4}){6}|[0-9]{26})(?= |$)"
)


def _recipient_account(layout: str | None, row: StatementRow) -> str | None:
    if layout != "velo-account-pdf-v1" or row.state != "posted" or row.amount >= 0:
        return None
    lines = row.raw.get("description_lines")
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        return None
    description = " ".join(" ".join(cast(list[str], lines)).split())
    match = _ACCOUNT.match(description)
    if not match or description.count("Na rachunek:") != 1:
        return None
    nrb = match[1].replace(" ", "")
    if int(nrb[2:] + "2521" + nrb[:2]) % 97 != 1:
        return None
    return "PL" + nrb


def _account_key(account: str) -> str:
    return hashlib.sha256(account.encode("ascii")).hexdigest()


def recipient_key(layout: str | None, row: StatementRow) -> str | None:
    account = _recipient_account(layout, row)
    return _account_key(account) if account else None


class SavedRecipientHint(ImportDTO):
    id: uuid.UUID
    category_id: uuid.UUID
    account_suffix: str | None
    updated_at: dt.datetime


async def list_recipient_hints(db: AsyncSession, owner: uuid.UUID) -> list[SavedRecipientHint]:
    hints = (
        await db.scalars(
            select(ImportRecipientHint)
            .join(Category, Category.id == ImportRecipientHint.category_id)
            .where(ImportRecipientHint.user_id == owner, Category.user_id == owner)
            .order_by(ImportRecipientHint.updated_at.desc(), ImportRecipientHint.id)
        )
    ).all()
    outstanding = {hint.recipient_key for hint in hints}
    suffixes = {}
    if outstanding:
        # Use the row stored with the original opt-in. Group memberships can change
        # on later decisions, while the statement revision and decision stay intact.
        originals = await db.stream(
            select(ImportRow.fields, ImportSource.layout)
            .select_from(ImportDecision)
            .join(
                ImportRow,
                ImportRow.id.cast(String) == ImportDecision.data["row_ids"][0].as_string(),
            )
            .join(ImportSource, ImportSource.id == ImportRow.source_id)
            .where(
                ImportDecision.user_id == owner,
                ImportRow.user_id == owner,
                ImportRow.batch_id == ImportDecision.batch_id,
                ImportSource.user_id == owner,
                ImportRow.kind == "statement",
                ImportDecision.data["remember_recipient"].as_boolean().is_(True),
            )
            .order_by(ImportDecision.created_at.desc())
        )
        try:
            async for fields, layout in originals:
                account = _recipient_account(layout, StatementRow.model_validate(fields))
                if account and (key := _account_key(account)) in outstanding:
                    suffixes[key] = account[-4:]
                    outstanding.remove(key)
                    if not outstanding:
                        break
        finally:
            await originals.close()
    return [
        SavedRecipientHint(
            id=hint.id,
            category_id=hint.category_id,
            account_suffix=suffixes.get(hint.recipient_key),
            updated_at=hint.updated_at,
        )
        for hint in hints
    ]


async def delete_recipient_hint(db: AsyncSession, owner: uuid.UUID, hint_id: uuid.UUID) -> None:
    await lock_document_mutations(db, owner)
    hint = await db.scalar(
        select(ImportRecipientHint).where(
            ImportRecipientHint.id == hint_id, ImportRecipientHint.user_id == owner
        )
    )
    if hint is None:
        return
    await db.delete(hint)
    await log_event(
        db,
        owner,
        "bank_import_recipient_hint",
        str(hint_id),
        "delete",
        old_state={"category_id": str(hint.category_id)},
    )
