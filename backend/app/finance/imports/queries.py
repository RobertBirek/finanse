"""Read only owner-scoped import state; never infer a ledger mutation."""

import datetime as dt
import uuid
from collections import defaultdict

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents.models import Document
from app.finance.imports.contracts import ImportKind, ScheduleRow, StatementRow
from app.finance.imports.errors import ImportError
from app.finance.imports.models import (
    ImportAutoPostJob,
    ImportBatch,
    ImportDecision,
    ImportEvidence,
    ImportGroup,
    ImportGroupRow,
    ImportRecipientHint,
    ImportRevision,
    ImportRow,
    ImportSource,
)
from app.finance.imports.recipient_hints import recipient_key
from app.finance.imports.schemas import (
    BatchDTO,
    CardStatementPlanObservation,
    ImportHistoryItem,
    ImportHistoryPage,
    ReviewGroupDTO,
    RowDTO,
    RowPage,
    SourceDTO,
)
from app.finance.imports.velo_card_breakdown import velo_card_breakdown
from app.finance.loan_schedule_models import LoanScheduleMembership, LoanScheduleRevision
from app.finance.loan_schedule_sources import source_activations
from app.finance.models import Category


async def card_statement_plans(
    db: AsyncSession, owner: uuid.UUID
) -> list[CardStatementPlanObservation]:
    records = (
        await db.execute(
            select(ImportSource, ImportRevision)
            .join(
                ImportRevision,
                (ImportRevision.id == ImportSource.current_revision_id)
                & (ImportRevision.user_id == owner),
            )
            .where(
                ImportSource.user_id == owner,
                ImportSource.bank == "velo",
                ImportSource.layout == "velo_card_v1",
            )
        )
    ).all()
    latest: dict[str, tuple[dt.date, list[CardStatementPlanObservation]]] = {}
    invalid_accounts: set[str] = set()
    for source, revision in records:
        result = revision.result or {}
        reference = source.account_reference or result.get("account_reference")
        if not isinstance(reference, str) or not reference:
            continue
        try:
            period_end = dt.date.fromisoformat(str(result.get("period_end")))
        except ValueError:
            invalid_accounts.add(reference)
            continue
        breakdown = velo_card_breakdown(result)
        observations = []
        if breakdown and (
            breakdown.installment_original_principal_pln is not None
            or breakdown.unassigned_installment_charges
        ):
            observations.append(
                CardStatementPlanObservation(
                    batch_id=source.batch_id,
                    source_id=source.id,
                    period_end=period_end,
                    breakdown=breakdown,
                )
            )
        previous = latest.get(reference)
        if previous is None or period_end > previous[0]:
            latest[reference] = (period_end, observations)
        elif period_end == previous[0]:
            previous[1].extend(observations)
    return [
        item
        for reference, (_, observations) in latest.items()
        if reference not in invalid_accounts
        for item in observations
    ]


def _unresolved_rows(owner: uuid.UUID) -> Select[tuple[int]]:
    return (
        select(func.count())
        .select_from(ImportRow)
        .join(ImportSource, ImportSource.current_revision_id == ImportRow.revision_id)
        .where(
            ImportRow.user_id == owner,
            ~select(ImportEvidence.id).where(ImportEvidence.row_id == ImportRow.id).exists(),
            ~select(ImportGroupRow.id)
            .join(ImportGroup, ImportGroup.id == ImportGroupRow.group_id)
            .join(
                ImportDecision,
                (ImportDecision.group_id == ImportGroup.id)
                & (ImportDecision.version == ImportGroup.version),
            )
            .where(
                ImportGroupRow.row_id == ImportRow.id,
                ImportGroup.user_id == owner,
                ImportGroup.state == "committed",
                ImportDecision.data["action"].as_string() == "card_plan",
            )
            .exists(),
            ~select(LoanScheduleMembership.id)
            .where(
                LoanScheduleMembership.source_row_id == ImportRow.id,
                LoanScheduleMembership.user_id == owner,
            )
            .exists(),
            ~select(LoanScheduleRevision.id)
            .join(ImportRevision, ImportRevision.id == LoanScheduleRevision.source_revision_id)
            .where(
                ImportRevision.source_id == ImportRow.source_id,
                ImportRevision.user_id == owner,
                LoanScheduleRevision.user_id == owner,
            )
            .exists(),
        )
    )


async def list_import_history(
    db: AsyncSession, owner: uuid.UUID, kind: ImportKind, *, offset: int, limit: int
) -> ImportHistoryPage:
    scope = (ImportBatch.user_id == owner, ImportBatch.kind == kind)
    total = await db.scalar(select(func.count()).select_from(ImportBatch).where(*scope))
    batches = (
        await db.scalars(
            select(ImportBatch)
            .where(*scope)
            .order_by(ImportBatch.created_at.desc(), ImportBatch.id)
            .offset(offset)
            .limit(limit)
        )
    ).all()
    if not batches:
        return ImportHistoryPage(items=[], total=total or 0, offset=offset, limit=limit)

    batch_ids = [batch.id for batch in batches]
    source_names: dict[uuid.UUID, list[str]] = defaultdict(list)
    for batch_id, name in await db.execute(
        select(ImportSource.batch_id, Document.original_name)
        .join(Document, (Document.id == ImportSource.document_id) & (Document.user_id == owner))
        .where(ImportSource.user_id == owner, ImportSource.batch_id.in_(batch_ids))
        .order_by(ImportSource.created_at, ImportSource.id)
    ):
        source_names[batch_id].append(name)
    unresolved = {
        batch_id: count
        for batch_id, count in await db.execute(
            _unresolved_rows(owner)
            .with_only_columns(ImportRow.batch_id, func.count())
            .where(ImportRow.batch_id.in_(batch_ids))
            .group_by(ImportRow.batch_id)
        )
    }
    return ImportHistoryPage(
        items=[
            ImportHistoryItem.model_validate(
                {
                    "id": batch.id,
                    "created_at": batch.created_at,
                    "archived_at": batch.archived_at,
                    "commit_state": batch.commit_state,
                    "source_names": source_names[batch.id],
                    "unresolved_count": unresolved.get(batch.id, 0),
                }
            )
            for batch in batches
        ],
        total=total or 0,
        offset=offset,
        limit=limit,
    )


async def get_batch(db: AsyncSession, owner: uuid.UUID, batch_id: uuid.UUID) -> BatchDTO | None:
    batch = await db.scalar(
        select(ImportBatch).where(ImportBatch.user_id == owner, ImportBatch.id == batch_id)
    )
    if batch is None:
        return None
    records = (
        await db.execute(
            select(ImportSource, Document, ImportRevision)
            .join(Document, (Document.id == ImportSource.document_id) & (Document.user_id == owner))
            .outerjoin(ImportRevision, ImportRevision.id == ImportSource.current_revision_id)
            .where(ImportSource.batch_id == batch_id, ImportSource.user_id == owner)
            .order_by(ImportSource.created_at, ImportSource.id)
        )
    ).all()
    revisions = (
        await db.scalars(
            select(ImportRevision)
            .where(ImportRevision.user_id == owner, ImportRevision.batch_id == batch_id)
            .order_by(ImportRevision.source_id, ImportRevision.number.desc())
        )
    ).all()
    latest: dict[uuid.UUID, ImportRevision] = {}
    for revision_entry in revisions:
        latest.setdefault(revision_entry.source_id, revision_entry)
    activations = (
        await source_activations(db, owner, batch_id) if batch.kind == "loan_schedule" else {}
    )
    sources = []
    auto_posts = (
        {
            job.revision_id: job
            for job in (
                await db.scalars(
                    select(ImportAutoPostJob)
                    .where(
                        ImportAutoPostJob.user_id == owner,
                        ImportAutoPostJob.revision_id.in_(
                            [revision.id for _, _, revision in records if revision is not None]
                        ),
                    )
                    .execution_options(populate_existing=True)
                )
            ).all()
        }
        if batch.kind == "statement"
        else {}
    )
    for source, document, revision in records:
        candidate = latest.get(source.id)
        auto_post = (
            auto_posts.get(source.current_revision_id) if source.current_revision_id else None
        )
        if candidate is not None and candidate.id == source.current_revision_id:
            candidate = None
        sources.append(
            SourceDTO.model_validate(
                {
                    "id": source.id,
                    "batch_id": batch_id,
                    "document_id": document.id,
                    "sha256": document.sha256_hash,
                    "original_name": document.original_name,
                    "bank": source.bank,
                    "layout": source.layout,
                    "parser_version": source.parser_version,
                    "processing_state": source.processing_state,
                    "validation_state": source.validation_state,
                    "current_revision_id": source.current_revision_id,
                    "candidate_revision_id": candidate.id if candidate else None,
                    "candidate_parser_version": candidate.parser_version if candidate else None,
                    "candidate_checks": candidate.checks if candidate else [],
                    "schedule_activations": activations.get(source.id, []),
                    "checks": revision.checks if revision else [],
                    "velo_card_breakdown": velo_card_breakdown(revision.result)
                    if revision
                    else None,
                    "has_account_reference": bool(source.account_reference),
                    "auto_post": {
                        "id": auto_post.id,
                        "state": auto_post.state,
                        "reason": auto_post.reason,
                        "posted_count": auto_post.posted_count,
                        "review_count": len(auto_post.row_reasons),
                        "manual": auto_post.manual,
                    }
                    if auto_post
                    else None,
                    "warnings": list(
                        dict.fromkeys(
                            [
                                *(revision.warnings if revision else []),
                                *(candidate.warnings if candidate else []),
                            ]
                        )
                    ),
                }
            )
        )
    unresolved = await db.scalar(_unresolved_rows(owner).where(ImportRow.batch_id == batch_id))
    groups = (
        await db.execute(
            select(ImportGroup, ImportDecision)
            .outerjoin(
                ImportDecision,
                (ImportDecision.group_id == ImportGroup.id)
                & (ImportDecision.user_id == owner)
                & (ImportDecision.version == ImportGroup.version),
            )
            .where(ImportGroup.user_id == owner, ImportGroup.batch_id == batch_id)
            .order_by(ImportGroup.created_at, ImportGroup.id)
        )
    ).all()
    membership = (
        await db.scalars(
            select(ImportGroupRow)
            .where(ImportGroupRow.user_id == owner, ImportGroupRow.batch_id == batch_id)
            .order_by(ImportGroupRow.row_id)
        )
    ).all()
    grouped_rows: dict[uuid.UUID, list[uuid.UUID]] = {}
    for member in membership:
        grouped_rows.setdefault(member.group_id, []).append(member.row_id)
    group_dtos = [
        ReviewGroupDTO.model_validate(
            {
                "id": group.id,
                "version": group.version,
                "state": group.state,
                "row_ids": grouped_rows.get(group.id, []),
                "decision": decision.data if decision else None,
            }
        )
        for group, decision in groups
    ]
    return BatchDTO.model_validate(
        {
            "id": batch.id,
            "kind": batch.kind,
            "version": batch.version,
            "archived_at": batch.archived_at,
            "commit_state": batch.commit_state,
            "sources": sources,
            "unresolved_count": unresolved or 0,
            "groups": group_dtos,
        }
    )


async def list_rows(
    db: AsyncSession,
    owner: uuid.UUID,
    batch_id: uuid.UUID,
    *,
    source_id: uuid.UUID | None,
    offset: int,
    limit: int,
    revision_id: uuid.UUID | None = None,
    unresolved_only: bool = False,
) -> RowPage:
    if offset < 0 or limit <= 0 or limit > 100:
        raise ImportError("invalid_pagination", "Nieprawidłowy zakres listy.", 422)
    batch = await db.scalar(
        select(ImportBatch.id).where(ImportBatch.id == batch_id, ImportBatch.user_id == owner)
    )
    if batch is None:
        raise ImportError("import_not_found", "Nie znaleziono importu.", 404)
    if (
        source_id is not None
        and await db.scalar(
            select(ImportSource.id).where(
                ImportSource.id == source_id,
                ImportSource.user_id == owner,
                ImportSource.batch_id == batch_id,
            )
        )
        is None
    ):
        raise ImportError("source_not_found", "Nie znaleziono źródła.", 404)
    if revision_id is not None and (
        source_id is None
        or await db.scalar(
            select(ImportRevision.id).where(
                ImportRevision.id == revision_id,
                ImportRevision.user_id == owner,
                ImportRevision.batch_id == batch_id,
                ImportRevision.source_id == source_id,
            )
        )
        is None
    ):
        raise ImportError("revision_not_found", "Nie znaleziono odczytu tego źródła.", 404)
    statement = (
        select(ImportRow, ImportSource.layout)
        .join(
            ImportSource, (ImportSource.id == ImportRow.source_id) & (ImportSource.user_id == owner)
        )
        .where(
            ImportRow.user_id == owner,
            ImportRow.batch_id == batch_id,
        )
    )
    if unresolved_only:
        open_ids = _unresolved_rows(owner).with_only_columns(ImportRow.id).correlate(None)
        statement = statement.where(
            ImportRow.id.in_(open_ids.where(ImportRow.batch_id == batch_id))
        )
    if revision_id is None:
        statement = statement.where(ImportSource.current_revision_id == ImportRow.revision_id)
    else:
        statement = statement.where(ImportRow.revision_id == revision_id)
    if source_id is not None:
        statement = statement.where(ImportRow.source_id == source_id)
    total = int(await db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    records = (
        await db.execute(
            statement.order_by(ImportRow.source_id, ImportRow.ordinal).offset(offset).limit(limit)
        )
    ).all()
    rows = [row for row, _ in records]
    items: list[RowDTO] = []
    keys: dict[uuid.UUID, str] = {}
    decisions = (
        await db.execute(
            select(ImportGroupRow.row_id, ImportDecision.data)
            .join(
                ImportGroup,
                (ImportGroup.id == ImportGroupRow.group_id) & (ImportGroup.user_id == owner),
            )
            .join(
                ImportDecision,
                (ImportDecision.group_id == ImportGroup.id)
                & (ImportDecision.user_id == owner)
                & (ImportDecision.version == ImportGroup.version),
            )
            .where(
                ImportGroupRow.user_id == owner,
                ImportGroupRow.batch_id == batch_id,
                ImportGroupRow.row_id.in_([row.id for row in rows]),
            )
        )
    ).all()
    row_decisions = {row_id: data for row_id, data in decisions}
    reasons = {}
    if revision_id is None and any(row.kind == "statement" for row in rows):
        posted_rows = select(ImportEvidence.row_id).where(
            ImportEvidence.user_id == owner, ImportEvidence.row_id.in_([row.id for row in rows])
        )
        posted_ids = set((await db.scalars(posted_rows)).all())
        jobs = (
            await db.scalars(
                select(ImportAutoPostJob).where(
                    ImportAutoPostJob.user_id == owner,
                    ImportAutoPostJob.revision_id.in_({row.revision_id for row in rows}),
                )
            )
        ).all()
        by_revision = {job.revision_id: job for job in jobs}
        reasons = {
            row.id: by_revision[row.revision_id].row_reasons.get(str(row.id))
            for row in rows
            if row.id not in posted_ids and row.revision_id in by_revision
        }
    for row, layout in records:
        value = (
            StatementRow.model_validate(row.fields)
            if row.kind == "statement"
            else ScheduleRow.model_validate(row.fields)
        )
        if (
            revision_id is None
            and isinstance(value, StatementRow)
            and (key := recipient_key(layout, value))
        ):
            keys[row.id] = key
        items.append(
            RowDTO.model_validate(
                {
                    "id": row.id,
                    "source_id": row.source_id,
                    "revision_id": row.revision_id,
                    "source_key": row.source_key,
                    "position": value.position,
                    "kind": row.kind,
                    "bank_fields": value if isinstance(value, StatementRow) else None,
                    "schedule_fields": value if isinstance(value, ScheduleRow) else None,
                    "decision": row_decisions.get(row.id),
                    "auto_post_reason": reasons.get(row.id),
                }
            )
        )
    if keys:
        matches = dict(
            (
                await db.execute(
                    select(ImportRecipientHint.recipient_key, Category.id)
                    .join(Category, Category.id == ImportRecipientHint.category_id)
                    .where(
                        ImportRecipientHint.user_id == owner,
                        Category.user_id == owner,
                        Category.is_active,
                        Category.type == "expense",
                        ImportRecipientHint.recipient_key.in_(set(keys.values())),
                    )
                )
            )
            .tuples()
            .all()
        )
        for item in items:
            if item.id in keys:
                item.can_remember_recipient = True
                item.recipient_category_id = matches.get(keys[item.id])
    return RowPage(items=items, total=total, offset=offset, limit=limit)
