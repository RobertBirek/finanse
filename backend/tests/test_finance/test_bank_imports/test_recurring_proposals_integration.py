"""PostgreSQL coverage for read-only recurring-import suggestions."""

import asyncio
import hashlib
import json
import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.documents.models import Document
from app.finance.conditional_recurring_obligations import (
    ConditionalObligationImportError,
    create,
    create_from_import,
    delete,
    update,
)
from app.finance.entities import create_account, create_category
from app.finance.imports.contracts import StatementRow
from app.finance.imports.models import (
    ImportBankIdentity,
    ImportBatch,
    ImportEvidence,
    ImportGroup,
    ImportRevision,
    ImportRow,
    ImportSource,
)
from app.finance.imports.recurring_discovery import (
    SeriesDecision,
    decide_series,
    discover_recurring_expenses,
)
from app.finance.imports.recurring_proposals import propose_recurring_expense
from app.finance.models import (
    ConditionalRecurringObligation,
    FinanceCommandReceipt,
    FinancialTransaction,
    Posting,
    ScheduledFinanceItem,
)
from app.finance.schemas import (
    AccountCreate,
    CategoryCreate,
    ConditionalRecurringObligationCreate,
    ConditionalRecurringObligationFromImportCreate,
    ConditionalRecurringObligationUpdate,
    PostingCreate,
    TransactionCreate,
)
from app.finance.transactions import create_transaction

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _counts(db: AsyncSession) -> tuple[int, int, int, int]:
    """The proposal read must not create ledger, evidence, or schedule records."""
    transaction_count = (
        await db.scalar(select(func.count()).select_from(FinancialTransaction))
    ) or 0
    posting_count = (await db.scalar(select(func.count()).select_from(Posting))) or 0
    evidence_count = (await db.scalar(select(func.count()).select_from(ImportEvidence))) or 0
    scheduled_item_count = (
        await db.scalar(select(func.count()).select_from(ScheduledFinanceItem))
    ) or 0
    return (
        transaction_count,
        posting_count,
        evidence_count,
        scheduled_item_count,
    )


async def _statement_source(
    db: AsyncSession,
    owner: uuid.UUID,
    batch: ImportBatch,
    *,
    bank: str = "velo",
    account_reference: str = "PL61109010140000071219812874",
    booking_date: date,
    reference: str,
    ordinal: int,
    description: str = "Synthetic streaming subscription",
    currency: str = "PLN",
) -> tuple[ImportSource, ImportRow]:
    """Persist a complete, current synthetic statement source and its posted expense row."""
    raw = f"synthetic-recurring-{reference}".encode()
    document = Document(
        user_id=owner,
        filename=f"{reference}.pdf",
        original_name=f"{reference}.pdf",
        mime_type="application/pdf",
        sha256_hash=hashlib.sha256(raw).hexdigest(),
        size_bytes=len(raw),
        storage_path=f"/test-fixture/{reference}.pdf",
        status="done",
        processing_method="bank_import",
    )
    db.add(document)
    await db.flush()
    row_value = StatementRow.model_validate(
        {
            "key": f"page-1-line-{ordinal}",
            "position": {"page": 1, "line": ordinal, "section": None},
            "booking_date": booking_date.isoformat(),
            "operation_date": None,
            "started_at": None,
            "completed_at": None,
            "description": description,
            "amount": -4900,
            "fee": 0,
            "currency": currency,
            "state": "posted",
            "balance_after": None,
            "bank_reference": reference,
            "raw": {"synthetic": "only"},
        }
    )
    source = ImportSource(
        user_id=owner,
        batch_id=batch.id,
        document_id=document.id,
        kind="statement",
        bank=bank,
        account_reference=account_reference,
        currency=currency,
        layout="velo_account_v1",
        parser_version="synthetic-v1",
        processing_state="ready",
        validation_state="passed",
    )
    db.add(source)
    await db.flush()
    revision = ImportRevision(
        user_id=owner,
        batch_id=batch.id,
        source_id=source.id,
        number=1,
        source_sha256=document.sha256_hash,
        parser_version="synthetic-v1",
        result={"account_reference": account_reference},
        checks=[],
        warnings=[],
    )
    db.add(revision)
    await db.flush()
    source.current_revision_id = revision.id
    fields = row_value.model_dump(mode="json")
    row = ImportRow(
        user_id=owner,
        batch_id=batch.id,
        source_id=source.id,
        revision_id=revision.id,
        kind="statement",
        ordinal=1,
        source_key=row_value.key,
        row_hash=hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest(),
        fields=fields,
    )
    db.add(row)
    await db.flush()
    return source, row


async def _recurring_case(
    db: AsyncSession,
    owner: uuid.UUID,
    *,
    history_reference: str = "stream-2026-02",
    first_history_description: str = "Synthetic streaming subscription",
    history_observations: tuple[tuple[date, str], ...] | None = None,
    current_booking_date: date = date(2026, 3, 5),
    currency: str = "PLN",
) -> tuple[ImportBatch, uuid.UUID, ImportRow]:
    """Seed three complete monthly observations, with two committed history rows."""
    account = await create_account(
        db, owner, AccountCreate(name="Synthetic Velo", type="checking", currency=currency)
    )
    account.bank_name = "Velo Bank"
    account.iban = "PL61109010140000071219812874"
    category = await create_category(
        db, owner, CategoryCreate(name="Synthetic subscriptions", type="expense")
    )
    batch = ImportBatch(user_id=owner, kind="statement", version=1, commit_state="committed")
    db.add(batch)
    await db.flush()
    observations = history_observations or (
        (date(2026, 1, 5), "stream-2026-01"),
        (date(2026, 2, 5), history_reference),
    )
    for ordinal, (observed_on, reference) in enumerate(observations, 1):
        _, row = await _statement_source(
            db,
            owner,
            batch,
            booking_date=observed_on,
            reference=reference,
            ordinal=ordinal,
            currency=currency,
            description=(
                first_history_description if ordinal == 1 else "Synthetic streaming subscription"
            ),
        )
        transaction = await create_transaction(
            db,
            owner,
            TransactionCreate(
                transaction_date=observed_on,
                description="Synthetic streaming subscription",
                type="expense",
                source="bank_import",
                postings=[
                    PostingCreate(
                        account_id=account.id,
                        source_amount=4900,
                        source_currency=currency,
                        base_amount_pln=4900 if currency == "PLN" else 19600,
                        fx_rate=1 if currency == "PLN" else 4,
                        direction="debit",
                    ),
                    PostingCreate(
                        category_id=category.id,
                        source_amount=4900 if currency == "PLN" else 19600,
                        base_amount_pln=4900 if currency == "PLN" else 19600,
                        direction="credit",
                    ),
                ],
            ),
        )
        group = ImportGroup(user_id=owner, batch_id=batch.id, state="committed", version=1)
        receipt = FinanceCommandReceipt(
            user_id=owner,
            action="synthetic.recurring.history",
            key=reference,
            request_hash="a" * 64,
            response_json={},
        )
        db.add_all([group, receipt])
        await db.flush()
        posting = next(item for item in transaction.postings if item.account_id == account.id)
        db.add_all(
            [
                ImportBankIdentity(
                    user_id=owner,
                    batch_id=batch.id,
                    group_id=group.id,
                    bank="velo",
                    account_id=account.id,
                    currency=currency,
                    strong_reference=reference,
                ),
                ImportEvidence(
                    user_id=owner,
                    batch_id=batch.id,
                    group_id=group.id,
                    row_id=row.id,
                    transaction_id=transaction.id,
                    posting_id=posting.id,
                    receipt_id=receipt.id,
                    component="whole",
                    attributed_source_amount=-4900,
                ),
            ]
        )
    _, current = await _statement_source(
        db,
        owner,
        batch,
        booking_date=current_booking_date,
        reference="stream-2026-03",
        ordinal=len(observations) + 1,
        currency=currency,
    )
    await db.flush()
    return batch, account.id, current


async def test_recurring_suggestion_returns_candidate_without_mutating_persisted_state(
    db_session: AsyncSession, owner
) -> None:
    """Fails if a valid advisory candidate writes a schedule, transaction, or evidence."""
    batch, account_id, current = await _recurring_case(db_session, owner.id)
    before = await _counts(db_session)

    response = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )

    assert response.status == "proposed"
    assert response.proposal is not None
    assert response.proposal.merchant == "synthetic streaming subscription"
    assert response.proposal.frequency == "monthly"
    assert response.proposal.amount_kind == "stable"
    assert response.proposal.amount_minor == -4900
    assert len(response.evidence) == 3
    assert await _counts(db_session) == before


async def test_discovery_lists_only_latest_verified_committed_expense_without_writing(
    db_session: AsyncSession, owner, other_owner
) -> None:
    batch, account_id, staging_row = await _recurring_case(
        db_session,
        owner.id,
        history_observations=(
            (date(2026, 1, 5), "jan"),
            (date(2026, 2, 5), "feb"),
            (date(2026, 3, 5), "mar"),
        ),
        current_booking_date=date(2026, 4, 5),
    )
    before = await _counts(db_session)
    page = await discover_recurring_expenses(db_session, owner.id, offset=0, limit=1)
    (item,) = page.items
    assert page.next_offset is None
    assert item.account_id == account_id and item.batch_id == batch.id
    assert item.row_id != staging_row.id
    evidence = await db_session.get(ImportEvidence, item.import_evidence_id)
    assert evidence is not None
    assert (evidence.row_id, evidence.transaction_id) == (item.row_id, item.transaction_id)
    assert item.analysis.proposal is not None
    assert item.analysis.proposal.frequency == "monthly"
    assert max(entry.occurred_on for entry in item.analysis.evidence) == date(2026, 3, 5)
    assert not (await discover_recurring_expenses(db_session, other_owner.id, 0, 10)).items
    assert await _counts(db_session) == before

    # A ledger posting no longer matching its statement cannot supply the third observation.
    evidence.attributed_source_amount += 1
    await db_session.flush()
    assert not (await discover_recurring_expenses(db_session, owner.id, 0, 1)).items


async def test_discovery_remembers_manual_series(
    db_session: AsyncSession, owner, other_owner
) -> None:
    await _recurring_case(
        db_session,
        owner.id,
        history_observations=(
            (date(2026, 1, 5), "jan"),
            (date(2026, 2, 5), "feb"),
            (date(2026, 3, 5), "mar"),
        ),
        current_booking_date=date(2026, 4, 5),
    )
    (item,) = (await discover_recurring_expenses(db_session, owner.id, 0, 10)).items
    from app.finance.imports.errors import ImportError

    with pytest.raises(ImportError):
        await decide_series(
            db_session, other_owner.id, item.import_evidence_id, SeriesDecision(action="manual")
        )
    decision = SeriesDecision(action="manual")
    first = await decide_series(db_session, owner.id, item.import_evidence_id, decision)
    assert first == await decide_series(db_session, owner.id, item.import_evidence_id, decision)
    assert not (await discover_recurring_expenses(db_session, owner.id, 0, 10)).items


async def test_discovery_advances_past_rejected_series(db_session: AsyncSession, owner) -> None:
    await _recurring_case(
        db_session,
        owner.id,
        history_observations=(
            (date(2026, 1, 5), "one"),
            (date(2026, 2, 5), "two"),
            (date(2026, 3, 5), "three"),
        ),
    )
    await _recurring_case(
        db_session,
        owner.id,
        currency="EUR",
        history_observations=(
            (date(2026, 7, 1), "four"),
            (date(2026, 7, 2), "five"),
            (date(2026, 7, 3), "six"),
        ),
    )
    first = await discover_recurring_expenses(db_session, owner.id, 0, 1)
    assert first.items == [] and first.next_offset == 1
    second = await discover_recurring_expenses(db_session, owner.id, first.next_offset, 1)
    assert len(second.items) == 1 and second.next_offset is None


async def test_import_conditional_obligation_retries_and_concurrent_cards_share_exact_evidence(
    db_session: AsyncSession, owner
) -> None:
    """PostgreSQL uniqueness, not proposal reads, prevents two concurrent import-card writes."""
    _batch, account_id, _current = await _recurring_case(db_session, owner.id)
    evidence = await db_session.scalar(
        select(ImportEvidence)
        .where(ImportEvidence.user_id == owner.id)
        .order_by(ImportEvidence.created_at)
        .limit(1)
    )
    assert evidence is not None
    fallback = await create_account(
        db_session,
        owner.id,
        AccountCreate(name="Synthetic fallback", type="checking", currency="PLN"),
    )
    data = ConditionalRecurringObligationFromImportCreate(
        name="Imported synthetic subscription",
        condition_key="synthetic_condition",
        condition_state="unknown",
        cadence="monthly",
        due_day=15,
        primary_account_id=account_id,
        primary_amount_minor=4900,
        primary_currency="PLN",
        fallback_account_id=fallback.id,
        fallback_currency="PLN",
        import_evidence_id=evidence.id,
    )
    before = await _counts(db_session)
    await db_session.commit()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def create(key: str):
        async with sessions() as session:
            record = await create_from_import(session, owner.id, data, idempotency_key=key)
            await session.commit()
            return record.id

    first, second = await asyncio.wait_for(
        asyncio.gather(create("parallel-import-a"), create("parallel-import-b")), 15
    )
    replay = await create("parallel-import-a")

    assert first == second == replay
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(ConditionalRecurringObligation)
            .where(
                ConditionalRecurringObligation.user_id == owner.id,
                ConditionalRecurringObligation.import_evidence_id == evidence.id,
            )
        )
    ) == 1
    assert await _counts(db_session) == before


async def test_distinct_import_evidence_concurrently_requires_a_fresh_duplicate_confirmation(
    db_session: AsyncSession, owner
) -> None:
    """A later card cannot reuse an empty duplicate list after another card creates one."""
    _batch, account_id, _current = await _recurring_case(db_session, owner.id)
    evidence_ids = list(
        (
            await db_session.scalars(
                select(ImportEvidence.id)
                .where(ImportEvidence.user_id == owner.id)
                .order_by(ImportEvidence.created_at)
                .limit(2)
            )
        ).all()
    )
    assert len(evidence_ids) == 2
    fallback = await create_account(
        db_session,
        owner.id,
        AccountCreate(name="Concurrent fallback", type="checking", currency="PLN"),
    )
    await db_session.commit()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def submit(evidence_id: uuid.UUID, key: str) -> str:
        async with sessions() as session:
            try:
                result = await create_from_import(
                    session,
                    owner.id,
                    ConditionalRecurringObligationFromImportCreate(
                        name=f"Imported {key}",
                        condition_key=key,
                        due_day=15,
                        primary_account_id=account_id,
                        primary_amount_minor=4900,
                        primary_currency="PLN",
                        fallback_account_id=fallback.id,
                        fallback_currency="PLN",
                        import_evidence_id=evidence_id,
                    ),
                    idempotency_key=key,
                )
                await session.commit()
                return str(result.id)
            except ConditionalObligationImportError as error:
                await session.rollback()
                return error.code

    outcomes = await asyncio.wait_for(
        asyncio.gather(
            submit(evidence_ids[0], "separate-evidence-a"),
            submit(evidence_ids[1], "separate-evidence-b"),
        ),
        15,
    )

    assert outcomes.count("existing_obligations_confirmation_stale") == 1
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(ConditionalRecurringObligation)
            .where(ConditionalRecurringObligation.user_id == owner.id)
        )
    ) == 1


async def test_ordinary_create_update_and_delete_complete_without_a_deadlock(
    db_session: AsyncSession, owner
) -> None:
    """All ordinary declaration mutations share the owner/resource lock discipline."""
    _batch, account_id, _current = await _recurring_case(db_session, owner.id)
    fallback = await create_account(
        db_session,
        owner.id,
        AccountCreate(name="Ordinary concurrent fallback", type="checking", currency="PLN"),
    )

    def payload(name: str) -> ConditionalRecurringObligationCreate:
        return ConditionalRecurringObligationCreate(
            name=name,
            condition_key=name,
            due_day=15,
            primary_account_id=account_id,
            primary_amount_minor=4900,
            primary_currency="PLN",
            fallback_account_id=fallback.id,
            fallback_currency="PLN",
        )

    edited = await create(db_session, owner.id, payload("Edited"))
    removable = await create(db_session, owner.id, payload("Removed"))
    await db_session.commit()
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def create_in_own_session() -> uuid.UUID:
        async with sessions() as session:
            result = await create(session, owner.id, payload("Created concurrently"))
            await session.commit()
            return result.id

    async def update_in_own_session() -> uuid.UUID:
        async with sessions() as session:
            result = await update(
                session,
                owner.id,
                edited.id,
                ConditionalRecurringObligationUpdate(name="Edited concurrently"),
            )
            assert result is not None
            await session.commit()
            return result.id

    async def delete_in_own_session() -> bool:
        async with sessions() as session:
            result = await delete(session, owner.id, removable.id)
            await session.commit()
            return result

    created_id, edited_id, deleted = await asyncio.wait_for(
        asyncio.gather(create_in_own_session(), update_in_own_session(), delete_in_own_session()),
        15,
    )

    assert edited_id == edited.id
    assert deleted is True
    assert (
        await db_session.scalar(
            select(ConditionalRecurringObligation)
            .where(ConditionalRecurringObligation.id == removable.id)
            .execution_options(populate_existing=True)
        )
        is None
    )
    persisted_edited = await db_session.scalar(
        select(ConditionalRecurringObligation)
        .where(ConditionalRecurringObligation.id == edited.id)
        .execution_options(populate_existing=True)
    )
    assert persisted_edited is not None
    assert persisted_edited.name == "Edited concurrently"
    assert (
        await db_session.scalar(
            select(ConditionalRecurringObligation)
            .where(ConditionalRecurringObligation.id == created_id)
            .execution_options(populate_existing=True)
        )
        is not None
    )


async def test_import_confirmation_rejects_a_changed_displayed_obligation(
    db_session: AsyncSession, owner
) -> None:
    """Confirmation binds the declaration values the user was shown, not only its UUID."""
    batch, account_id, current = await _recurring_case(db_session, owner.id, currency="EUR")
    fallback = await create_account(
        db_session,
        owner.id,
        AccountCreate(name="Snapshot fallback", type="checking", currency="PLN"),
    )
    displayed = ConditionalRecurringObligation(
        user_id=owner.id,
        name="Displayed obligation",
        condition_key="displayed",
        condition_state="unknown",
        cadence="monthly",
        due_month=None,
        due_day=15,
        primary_account_id=account_id,
        primary_amount_minor=4900,
        primary_currency="EUR",
        fallback_account_id=fallback.id,
        fallback_amount_minor=None,
        fallback_currency="PLN",
        is_active=True,
    )
    db_session.add(displayed)
    await db_session.flush()

    proposal = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )
    assert proposal.proposal is not None and proposal.proposal.currency == "EUR"
    assert proposal.existing_conditional_obligation_snapshot is not None
    assert [item.id for item in proposal.existing_conditional_obligations] == [displayed.id]
    evidence = await db_session.scalar(
        select(ImportEvidence)
        .where(ImportEvidence.user_id == owner.id)
        .order_by(ImportEvidence.created_at)
        .limit(1)
    )
    assert evidence is not None
    changed = await update(
        db_session,
        owner.id,
        displayed.id,
        ConditionalRecurringObligationUpdate(name="Changed after confirmation"),
    )
    assert changed is not None

    with pytest.raises(ConditionalObligationImportError) as raised:
        await create_from_import(
            db_session,
            owner.id,
            ConditionalRecurringObligationFromImportCreate(
                name="New imported obligation",
                condition_key="new_import",
                due_day=16,
                primary_account_id=account_id,
                primary_amount_minor=4900,
                primary_currency="EUR",
                fallback_account_id=fallback.id,
                fallback_currency="PLN",
                import_evidence_id=evidence.id,
                existing_obligation_ids=[displayed.id],
                existing_obligation_snapshot=proposal.existing_conditional_obligation_snapshot,
            ),
            idempotency_key="changed-visible-obligation",
        )

    assert raised.value.code == "existing_obligations_confirmation_stale"


async def test_recurring_suggestion_keeps_read_only_evidence_when_unrelated_schedule_identity_is_unknown(
    db_session: AsyncSession, owner
) -> None:
    """A free-form equivalent schedule prevents a safe-new claim but keeps evidence reviewable."""
    batch, account_id, current = await _recurring_case(db_session, owner.id)
    category = await create_category(
        db_session, owner.id, CategoryCreate(name="Synthetic unrelated", type="expense")
    )
    for number in range(31):
        await create_transaction(
            db_session,
            owner.id,
            TransactionCreate(
                transaction_date=date(2023, 1, 1),
                description=f"Unrelated expense {number}",
                type="expense",
                source="manual",
                postings=[
                    PostingCreate(
                        account_id=account_id,
                        source_amount=100,
                        base_amount_pln=100,
                        direction="debit",
                    ),
                    PostingCreate(
                        category_id=category.id,
                        source_amount=100,
                        base_amount_pln=100,
                        direction="credit",
                    ),
                ],
            ),
        )
    db_session.add(
        ScheduledFinanceItem(
            user_id=owner.id,
            name="SYNTHETIC STREAMING SUBSCRIPTION",
            type="expense",
            account_id=account_id,
            category_id=category.id,
            currency="PLN",
            cadence="monthly",
            due_day=1,
            amount_method="fixed",
            fixed_amount_pln=100,
            is_active=True,
        )
    )
    await db_session.flush()
    before = await _counts(db_session)

    response = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )

    assert response.status == "uncertain"
    assert response.reason == "existing_schedule_identity_uncertain"
    assert response.proposal is None
    assert len(response.evidence) == 3
    assert await _counts(db_session) == before


async def test_pln_recurring_suggestion_does_not_require_foreign_obligation_confirmation(
    db_session: AsyncSession, owner
) -> None:
    """Conditional-obligation confirmation applies to the foreign-currency creation flow."""
    batch, account_id, current = await _recurring_case(db_session, owner.id)
    fallback = await create_account(
        db_session,
        owner.id,
        AccountCreate(name="Synthetic fallback", type="checking", currency="PLN"),
    )
    db_session.add(
        ConditionalRecurringObligation(
            user_id=owner.id,
            name="Other conditional payment",
            condition_key="synthetic_condition",
            condition_state="unknown",
            cadence="monthly",
            due_month=None,
            due_day=5,
            primary_account_id=account_id,
            primary_amount_minor=4900,
            primary_currency="PLN",
            fallback_account_id=fallback.id,
            fallback_amount_minor=None,
            fallback_currency="PLN",
            is_active=True,
        )
    )
    await db_session.flush()
    before = await _counts(db_session)

    response = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )

    assert response.status == "proposed"
    assert response.proposal is not None
    assert response.existing_conditional_obligations == ()
    assert response.existing_conditional_obligation_snapshot is None
    assert await _counts(db_session) == before


async def test_recurring_suggestion_matches_nfkc_equivalent_historical_merchant_descriptions(
    db_session: AsyncSession, owner
) -> None:
    """Byte-distinct NFKC forms are inspected rather than silently omitted from history."""
    batch, account_id, current = await _recurring_case(
        db_session,
        owner.id,
        first_history_description="Ｓｙｎｔｈｅｔｉｃ streaming subscription",
    )

    response = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )

    assert response.status == "proposed"
    assert response.proposal is not None
    assert len(response.evidence) == 3


async def test_recurring_suggestion_keeps_annual_observation_at_two_year_tolerance_boundary(
    db_session: AsyncSession, owner
) -> None:
    """The bounded query retains an annual observation three days before its anniversary."""
    batch, account_id, current = await _recurring_case(
        db_session,
        owner.id,
        history_observations=(
            (date(2026, 2, 27), "stream-2026-02"),
            (date(2027, 2, 28), "stream-2027-02"),
        ),
        current_booking_date=date(2028, 3, 1),
    )

    response = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )

    assert response.status == "proposed"
    assert response.proposal is not None
    assert response.proposal.frequency == "annual"
    assert len(response.evidence) == 3


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("iban", "current_source_account_uncertain"),
        ("bank", "current_source_account_uncertain"),
    ],
)
async def test_recurring_suggestion_rejects_unbound_current_source_without_mutation(
    db_session: AsyncSession, owner, change: str, reason: str
) -> None:
    """Fails if an IBAN or bank-provenance mismatch becomes an advisory candidate."""
    batch, account_id, current = await _recurring_case(db_session, owner.id)
    source = await db_session.get(ImportSource, current.source_id)
    assert source is not None
    if change == "iban":
        source.account_reference = "PL02114020040000300201355387"
    else:
        source.bank = "ing"
    await db_session.flush()
    before = await _counts(db_session)

    response = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )

    assert response.status == "uncertain"
    assert response.reason == reason
    assert response.proposal is None
    assert await _counts(db_session) == before


async def test_recurring_suggestion_does_not_disclose_another_owners_current_row(
    db_session: AsyncSession, owner, other_owner
) -> None:
    """Fails if a caller can use another owner's import row to obtain a candidate."""
    batch, account_id, current = await _recurring_case(db_session, owner.id)
    before = await _counts(db_session)

    response = await propose_recurring_expense(
        db_session, other_owner.id, batch.id, current.id, account_id
    )

    assert response.status == "uncertain"
    assert response.reason == "current_row_not_found_or_not_current"
    assert response.proposal is None
    assert response.evidence == ()
    assert await _counts(db_session) == before


async def test_recurring_suggestion_rejects_history_with_a_different_canonical_reference(
    db_session: AsyncSession, owner
) -> None:
    """Fails if group identity is allowed to validate a different historical statement row."""
    batch, account_id, current = await _recurring_case(
        db_session, owner.id, history_reference="statement-reference"
    )
    identity = await db_session.scalar(
        select(ImportBankIdentity).where(
            ImportBankIdentity.strong_reference == "statement-reference"
        )
    )
    assert identity is not None
    identity.strong_reference = "other-group-reference"
    await db_session.flush()
    before = await _counts(db_session)

    response = await propose_recurring_expense(
        db_session, owner.id, batch.id, current.id, account_id
    )

    assert response.status == "uncertain"
    assert response.reason == "historical_identity_uncertain"
    assert response.proposal is None
    assert await _counts(db_session) == before


async def test_statement_monitor_is_owner_scoped_and_respects_series_decision(
    db_session: AsyncSession, owner, other_owner
) -> None:
    from app.finance.imports.subscription_review import subscription_reviews

    _, account_id, _ = await _recurring_case(
        db_session,
        owner.id,
        history_observations=tuple((date(2026, m, 5), f"month-{m}") for m in (1, 2, 3)),
        current_booking_date=date(2026, 4, 5),
    )
    today = date(2026, 4, 12)
    category = await db_session.scalar(
        select(Posting.category_id).where(Posting.category_id.is_not(None))
    )
    assert category is not None

    def schedule() -> ScheduledFinanceItem:
        return ScheduledFinanceItem(
            user_id=owner.id,
            account_id=account_id,
            name="Synthetic streaming subscription",
            category_id=category,
            currency="PLN",
            type="expense",
            cadence="monthly",
            due_day=5,
            amount_method="fixed",
            fixed_amount_pln=4900,
            is_active=True,
        )

    db_session.add(schedule())
    await db_session.flush()
    before = await _counts(db_session)
    (signal,) = await subscription_reviews(db_session, owner.id, today)
    assert signal.schedule == "Synthetic streaming subscription"
    assert signal.status == "not_seen" and signal.account_id == account_id
    assert len(signal.charges) == 3 and all(c.statement for c in signal.charges)
    assert not await subscription_reviews(db_session, other_owner.id, today)
    assert await _counts(db_session) == before
    db_session.add(schedule())
    await db_session.flush()
    (ambiguous,) = await subscription_reviews(db_session, owner.id, today)
    assert ambiguous.multiple_schedules and ambiguous.schedule is None
    (item,) = (await discover_recurring_expenses(db_session, owner.id, 0, 10)).items
    await decide_series(
        db_session, owner.id, item.import_evidence_id, SeriesDecision(action="manual")
    )
    assert not await subscription_reviews(db_session, owner.id, today)
