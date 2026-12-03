"""Saved statement comparisons and detection of later ledger changes."""

import hashlib
import json
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import log_event
from app.finance.document_guards import lock_document_mutations
from app.finance.models import Account, BalanceReconciliationRecord, FinancialTransaction, Posting


async def ledger_snapshot(db: AsyncSession, owner: UUID, account: UUID, day: date) -> tuple[int, str]:
    rows = (await db.execute(
        select(Posting.id, Posting.direction, Posting.source_amount, FinancialTransaction.date)
        .join(FinancialTransaction, FinancialTransaction.id == Posting.transaction_id)
        .where(
            Posting.account_id == account,
            FinancialTransaction.user_id == owner,
            FinancialTransaction.date <= day,
            FinancialTransaction.is_pending.is_(False),
        )
        .order_by(Posting.id)
    )).all()
    ledger = sum(amount if direction == "credit" else -amount for _, direction, amount, _ in rows)
    canonical = [[str(pid), direction, amount, booked.isoformat()] for pid, direction, amount, booked in rows]
    fingerprint = hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).hexdigest()
    return ledger, fingerprint


async def save_reconciliation(
    db: AsyncSession, owner: UUID, account_id: UUID, day: date, statement: int
) -> BalanceReconciliationRecord | None:
    await lock_document_mutations(db, owner)
    account = await db.scalar(
        select(Account).where(Account.id == account_id, Account.user_id == owner).with_for_update()
    )
    if account is None:
        return None
    ledger, fingerprint = await ledger_snapshot(db, owner, account_id, day)
    record = BalanceReconciliationRecord(
        user_id=owner, account_id=account_id, day=day, currency=account.currency,
        ledger_minor=ledger, statement_minor=statement, fingerprint=fingerprint,
    )
    db.add(record)
    await db.flush()
    await log_event(db, owner, "balance_reconciliation", str(record.id), "create")
    return record


async def reconciliation_history(
    db: AsyncSession, owner: UUID, account_id: UUID
) -> list[tuple[BalanceReconciliationRecord, bool]] | None:
    account = await db.scalar(select(Account).where(Account.id == account_id, Account.user_id == owner))
    if account is None:
        return None
    records = (await db.scalars(
        select(BalanceReconciliationRecord)
        .where(BalanceReconciliationRecord.user_id == owner, BalanceReconciliationRecord.account_id == account_id)
        .order_by(BalanceReconciliationRecord.day.desc(), BalanceReconciliationRecord.created_at.desc())
    )).all()
    result = []
    fingerprints: dict[date, str] = {}
    for record in records:
        if record.day not in fingerprints:
            _, fingerprints[record.day] = await ledger_snapshot(db, owner, account_id, record.day)
        result.append((record, account.currency != record.currency or fingerprints[record.day] != record.fingerprint))
    return result
