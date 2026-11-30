"""Pure domain contracts for conditional recurring obligations."""

import uuid
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.categorization_context import digest
from app.finance.imports.models import ImportEvidence
from app.finance.models import Account, FinanceCommandReceipt, FinancialTransaction, Posting
from app.finance.models import ConditionalRecurringObligation as ObligationRecord
from app.finance.queries import lock_accounts
from app.finance.schemas import (
    ConditionalRecurringObligationCreate,
    ConditionalRecurringObligationFromImportCreate,
    ConditionalRecurringObligationResponse,
    ConditionalRecurringObligationUpdate,
)

Currency = Literal["PLN", "EUR", "USD"]
Cadence = Literal["monthly", "annual"]
ConditionState = Literal["satisfied", "not_satisfied", "unknown"]
ObligationVariant = Literal["primary", "fallback"]
CREATE_FROM_IMPORT_ACTION = "conditional_obligation.create_from_import"


class ConditionalObligationImportError(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code


async def existing_obligation_ids_for_account_currency(
    db: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID, currency: str
) -> list[uuid.UUID]:
    records = await existing_obligations_for_account_currency(db, user_id, account_id, currency)
    return [record.id for record in records]


async def existing_obligations_for_account_currency(
    db: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID, currency: str
) -> list[ObligationRecord]:
    return list(
        (
            await db.scalars(
                select(ObligationRecord)
                .where(
                    ObligationRecord.user_id == user_id,
                    ObligationRecord.is_active.is_(True),
                    or_(
                        and_(
                            ObligationRecord.primary_account_id == account_id,
                            ObligationRecord.primary_currency == currency,
                        ),
                        and_(
                            ObligationRecord.fallback_account_id == account_id,
                            ObligationRecord.fallback_currency == currency,
                        ),
                    ),
                )
                .order_by(ObligationRecord.id)
            )
        ).all()
    )


def existing_obligation_snapshot(
    *,
    account_id: uuid.UUID,
    currency: str,
    obligations: Sequence[ObligationRecord],
) -> str:
    """Bind the fields displayed in the duplicate-warning confirmation."""
    return digest(
        {
            "schema": "conditional-obligation-existing-v1",
            "account_id": str(account_id),
            "currency": currency,
            "obligations": [
                {
                    "id": str(obligation.id),
                    "name": obligation.name,
                    "cadence": obligation.cadence,
                    "due_day": obligation.due_day,
                    "primary_amount_minor": obligation.primary_amount_minor,
                    "primary_currency": obligation.primary_currency,
                }
                for obligation in obligations
            ],
        }
    )


async def _lock_obligation_resources(
    db: AsyncSession,
    user_id: uuid.UUID,
    resources: set[tuple[uuid.UUID, str]],
) -> None:
    """Acquire all declaration write scopes in the same order until transaction end."""
    await _lock_obligation_owner(db, user_id)
    for account_id, currency in sorted(resources, key=lambda value: (str(value[0]), value[1])):
        await db.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(
                        f"conditional:{user_id}:{account_id}:{currency.upper()}",
                        0,
                    )
                )
            )
        )


async def _lock_obligation_owner(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Serialize owner-scoped declaration reads before any visible list is checked."""
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"conditional:{user_id}", 0)))
    )


def _record_resources(record: ObligationRecord) -> set[tuple[uuid.UUID, str]]:
    return {
        (record.primary_account_id, record.primary_currency),
        (record.fallback_account_id, record.fallback_currency),
    }


class NativeAmount(BaseModel):
    """An amount in the source currency, never a converted forecast value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    amount_minor: StrictInt = Field(gt=0)
    source_currency: Currency


class ConditionalRecurringObligation(BaseModel):
    """A conditional expense with explicit native-currency outcomes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    condition_key: str
    cadence: Cadence
    due_month: StrictInt | None = Field(default=None, ge=1, le=12)
    due_day: StrictInt = Field(ge=1, le=28)
    primary: NativeAmount
    fallback: NativeAmount | None

    @field_validator("condition_key")
    @classmethod
    def validate_condition_key(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("condition_key must not be blank")
        return value

    @model_validator(mode="after")
    def validate_recurrence_anchor(self) -> "ConditionalRecurringObligation":
        if self.cadence == "annual" and self.due_month is None:
            raise ValueError("annual obligations require due_month")
        if self.cadence == "monthly" and self.due_month is not None:
            raise ValueError("monthly obligations must not set due_month")
        return self


class ConditionalForecastStatus(BaseModel):
    """An intentionally non-numeric forecast result for this foundation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["unavailable"] = "unavailable"
    reason: Literal[
        "condition_unresolved",
        "fallback_amount_unknown",
        "native_currency_forecast_unsupported",
    ]
    selected_variant: ObligationVariant | None
    native_amount: NativeAmount | None


def forecast_status(
    obligation: ConditionalRecurringObligation, *, condition_state: ConditionState
) -> ConditionalForecastStatus:
    """Expose the selected native amount without projecting or converting it."""
    if condition_state not in {"satisfied", "not_satisfied", "unknown"}:
        raise ValueError("condition_state is invalid")
    if condition_state == "unknown":
        return ConditionalForecastStatus(
            reason="condition_unresolved",
            selected_variant=None,
            native_amount=None,
        )
    selected_variant: ObligationVariant = (
        "primary" if condition_state == "satisfied" else "fallback"
    )
    native_amount = getattr(obligation, selected_variant)
    if native_amount is None:
        return ConditionalForecastStatus(
            reason="fallback_amount_unknown",
            selected_variant=selected_variant,
            native_amount=None,
        )
    return ConditionalForecastStatus(
        reason="native_currency_forecast_unsupported",
        selected_variant=selected_variant,
        native_amount=native_amount,
    )


def occurrences(obligation: ObligationRecord, *, start: date, end: date) -> list[date]:
    """Return calendar dates only; no amount conversion or ledger side effect."""
    if obligation.cadence == "annual":
        if obligation.due_month is None:
            raise ValueError("Annual obligation is missing due_month")
        return [
            date(year, obligation.due_month, obligation.due_day)
            for year in range(start.year, end.year + 1)
            if start <= date(year, obligation.due_month, obligation.due_day) <= end
        ]
    result: list[date] = []
    month = start.replace(day=1)
    while month <= end:
        due = month.replace(day=obligation.due_day)
        if start <= due <= end:
            result.append(due)
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return result


async def _validate_accounts(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    primary_account_id: uuid.UUID,
    primary_currency: str,
    fallback_account_id: uuid.UUID,
    fallback_currency: str,
) -> None:
    if primary_account_id == fallback_account_id:
        raise ValueError("Primary and fallback accounts must be different")
    accounts = await lock_accounts(
        db, user_id, {primary_account_id, fallback_account_id}, exclusive=True
    )
    for role, account_id, currency in (
        ("Primary", primary_account_id, primary_currency),
        ("Fallback", fallback_account_id, fallback_currency),
    ):
        account = accounts.get(account_id)
        if account is None:
            raise ValueError(f"{role} obligation account not found")
        if not account.is_active or not account.is_budget_account:
            raise ValueError(f"{role} obligation requires an active budget account")
        if account.currency.upper() != currency:
            raise ValueError(f"{role} obligation currency does not match account currency")


def _validate_anchor(cadence: str, due_month: int | None) -> None:
    if cadence == "annual" and due_month is None:
        raise ValueError("due_month is required for annual cadence")
    if cadence == "monthly" and due_month is not None:
        raise ValueError("due_month must be omitted for monthly cadence")


async def create(
    db: AsyncSession, user_id: uuid.UUID, data: ConditionalRecurringObligationCreate
) -> ObligationRecord:
    await _lock_obligation_resources(
        db,
        user_id,
        {
            (data.primary_account_id, data.primary_currency),
            (data.fallback_account_id, data.fallback_currency),
        },
    )
    await _validate_accounts(
        db,
        user_id,
        primary_account_id=data.primary_account_id,
        primary_currency=data.primary_currency,
        fallback_account_id=data.fallback_account_id,
        fallback_currency=data.fallback_currency,
    )
    record = ObligationRecord(user_id=user_id, **data.model_dump())
    db.add(record)
    await db.flush()
    return record


async def create_from_import(
    db: AsyncSession,
    user_id: uuid.UUID,
    data: ConditionalRecurringObligationFromImportCreate,
    *,
    idempotency_key: str,
) -> ObligationRecord:
    """Create one declaration from one exact, owner-scoped import evidence record.

    The receipt lock makes identical retries deterministic; the evidence row
    lock and database unique constraint protect distinct concurrent requests.
    """
    request_hash = digest(data.model_dump(mode="json"))
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtext(f"{CREATE_FROM_IMPORT_ACTION}:{user_id}:{idempotency_key}")
            )
        )
    )
    receipt = await db.scalar(
        select(FinanceCommandReceipt).where(
            FinanceCommandReceipt.user_id == user_id,
            FinanceCommandReceipt.action == CREATE_FROM_IMPORT_ACTION,
            FinanceCommandReceipt.key == idempotency_key,
        )
    )
    if receipt is not None:
        if receipt.request_hash != request_hash:
            raise ConditionalObligationImportError(
                409,
                "idempotency_key_reused",
                "Idempotency key belongs to a different import obligation request.",
            )
        if receipt.entity_id is None:
            raise ConditionalObligationImportError(
                409, "receipt_invalid", "Import obligation receipt has no result."
            )
        replay = await db.scalar(
            select(ObligationRecord).where(
                ObligationRecord.id == receipt.entity_id,
                ObligationRecord.user_id == user_id,
            )
        )
        if replay is None:
            raise ConditionalObligationImportError(
                409, "receipt_result_missing", "Import obligation receipt result is unavailable."
            )
        return replay

    await _lock_obligation_resources(
        db,
        user_id,
        {
            (data.primary_account_id, data.primary_currency),
            (data.fallback_account_id, data.fallback_currency),
        },
    )
    evidence_row = await db.execute(
        select(ImportEvidence, Posting, FinancialTransaction, Account)
        .join(Posting, Posting.id == ImportEvidence.posting_id)
        .join(FinancialTransaction, FinancialTransaction.id == ImportEvidence.transaction_id)
        .outerjoin(Account, Account.id == Posting.account_id)
        .where(
            ImportEvidence.id == data.import_evidence_id,
            ImportEvidence.user_id == user_id,
        )
        .with_for_update(of=ImportEvidence)
    )
    evidence, posting, transaction, posting_account = evidence_row.one_or_none() or (
        None,
        None,
        None,
        None,
    )
    if evidence is None:
        raise ConditionalObligationImportError(
            404, "import_evidence_not_found", "Import evidence not found."
        )
    if posting is None or transaction is None or posting_account is None:
        raise ConditionalObligationImportError(
            422, "import_evidence_invalid", "Import evidence does not prove an imported expense."
        )
    if (
        transaction.source != "bank_import"
        or transaction.type != "expense"
        or transaction.user_id != user_id
        or posting.transaction_id != evidence.transaction_id
        or posting.account_id is None
        or posting_account.user_id != user_id
        or posting.direction != "debit"
    ):
        raise ConditionalObligationImportError(
            422, "import_evidence_invalid", "Import evidence does not prove an imported expense."
        )
    if (
        posting.account_id != data.primary_account_id
        or posting.source_currency.upper() != data.primary_currency
        or abs(posting.source_amount) != data.primary_amount_minor
    ):
        raise ConditionalObligationImportError(
            422,
            "import_evidence_mismatch",
            "Primary account, native currency, or amount does not match import evidence.",
        )

    await _validate_accounts(
        db,
        user_id,
        primary_account_id=data.primary_account_id,
        primary_currency=data.primary_currency,
        fallback_account_id=data.fallback_account_id,
        fallback_currency=data.fallback_currency,
    )
    existing_records = await existing_obligations_for_account_currency(
        db, user_id, data.primary_account_id, data.primary_currency
    )
    existing_ids = [record.id for record in existing_records]
    expected_snapshot = existing_obligation_snapshot(
        account_id=data.primary_account_id,
        currency=data.primary_currency,
        obligations=existing_records,
    )
    if existing_ids and (
        data.existing_obligation_ids != existing_ids
        or data.existing_obligation_snapshot != expected_snapshot
    ):
        raise ConditionalObligationImportError(
            409,
            "existing_obligations_confirmation_stale",
            "Existing conditional obligations changed; review and confirm them again.",
        )
    if not existing_ids and (
        data.existing_obligation_ids or data.existing_obligation_snapshot is not None
    ):
        raise ConditionalObligationImportError(
            409,
            "existing_obligations_confirmation_stale",
            "Existing conditional obligations changed; review and confirm them again.",
        )
    existing = await db.scalar(
        select(ObligationRecord).where(
            ObligationRecord.user_id == user_id,
            ObligationRecord.import_evidence_id == evidence.id,
        )
    )
    if existing is None:
        try:
            async with db.begin_nested():
                record = ObligationRecord(
                    user_id=user_id,
                    **data.model_dump(
                        exclude={
                            "import_evidence_id",
                            "existing_obligation_ids",
                            "existing_obligation_snapshot",
                        }
                    ),
                    import_evidence_id=evidence.id,
                )
                db.add(record)
                await db.flush()
        except IntegrityError:
            existing = await db.scalar(
                select(ObligationRecord).where(
                    ObligationRecord.user_id == user_id,
                    ObligationRecord.import_evidence_id == evidence.id,
                )
            )
            if existing is None:
                raise
            record = existing
    else:
        record = existing

    db.add(
        FinanceCommandReceipt(
            user_id=user_id,
            action=CREATE_FROM_IMPORT_ACTION,
            key=idempotency_key,
            request_hash=request_hash,
            entity_id=record.id,
            result_ids=[str(record.id), str(evidence.id)],
            response_json=ConditionalRecurringObligationResponse.model_validate(record).model_dump(
                mode="json"
            ),
        )
    )
    await db.flush()
    return record


async def list_for_owner(db: AsyncSession, user_id: uuid.UUID) -> list[ObligationRecord]:
    return list(
        (
            await db.execute(
                select(ObligationRecord)
                .where(ObligationRecord.user_id == user_id)
                .order_by(
                    ObligationRecord.is_active.desc(),
                    ObligationRecord.cadence,
                    ObligationRecord.due_month,
                    ObligationRecord.due_day,
                    ObligationRecord.name,
                )
            )
        ).scalars()
    )


async def update(
    db: AsyncSession,
    user_id: uuid.UUID,
    obligation_id: uuid.UUID,
    data: ConditionalRecurringObligationUpdate,
) -> ObligationRecord | None:
    await _lock_obligation_owner(db, user_id)
    record = await db.scalar(
        select(ObligationRecord)
        .where(ObligationRecord.id == obligation_id, ObligationRecord.user_id == user_id)
        .with_for_update()
    )
    if record is None:
        return None
    update_data = data.model_dump(exclude_unset=True)
    cadence = update_data.get("cadence", record.cadence)
    due_month = update_data.get("due_month", record.due_month)
    _validate_anchor(cadence, due_month)
    new_primary_account_id = update_data.get("primary_account_id", record.primary_account_id)
    new_primary_currency = update_data.get("primary_currency", record.primary_currency)
    new_fallback_account_id = update_data.get("fallback_account_id", record.fallback_account_id)
    new_fallback_currency = update_data.get("fallback_currency", record.fallback_currency)
    await _lock_obligation_resources(
        db,
        user_id,
        _record_resources(record)
        | {
            (new_primary_account_id, new_primary_currency),
            (new_fallback_account_id, new_fallback_currency),
        },
    )
    await _validate_accounts(
        db,
        user_id,
        primary_account_id=new_primary_account_id,
        primary_currency=new_primary_currency,
        fallback_account_id=new_fallback_account_id,
        fallback_currency=new_fallback_currency,
    )
    for key, value in update_data.items():
        setattr(record, key, value)
    await db.flush()
    return record


async def delete(db: AsyncSession, user_id: uuid.UUID, obligation_id: uuid.UUID) -> bool:
    await _lock_obligation_owner(db, user_id)
    record = await db.scalar(
        select(ObligationRecord)
        .where(ObligationRecord.id == obligation_id, ObligationRecord.user_id == user_id)
        .with_for_update()
    )
    if record is None:
        return False
    await _lock_obligation_resources(db, user_id, _record_resources(record))
    await db.delete(record)
    await db.flush()
    return True
