"""Read-only finance worklist assembled from existing domain records."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.cashflow import get_cashflow_forecast
from app.finance.imports.models import ImportBatch
from app.finance.models import FinancialDocument


class FinanceReviewItem(BaseModel):
    kind: Literal["payment", "document", "import"]
    source_id: str
    title: str
    reason: str
    due_date: date | None = None
    href: str


class FinanceReviewQueue(BaseModel):
    items: list[FinanceReviewItem]
    truncated: bool


async def finance_review_queue(db: AsyncSession, user_id: uuid.UUID) -> FinanceReviewQueue:
    forecast = await get_cashflow_forecast(db, user_id)
    items: list[FinanceReviewItem] = []
    for suggestion in forecast.suggestions:
        if suggestion.status not in {"match_uncertain", "overdue_uncertain"}:
            continue
        items.append(
            FinanceReviewItem(
                kind="payment",
                source_id=suggestion.source_key or "",
                title=suggestion.name,
                reason="Sprawdź, czy płatność została wykonana.",
                due_date=suggestion.due_date,
                href="/finances/cashflow",
            )
        )
    documents = (
        await db.scalars(
            select(FinancialDocument)
            .where(
                FinancialDocument.user_id == user_id,
                FinancialDocument.review == "draft",
                FinancialDocument.lifecycle == "active",
            )
            .order_by(FinancialDocument.created_at.desc(), FinancialDocument.id)
            .limit(13)
        )
    ).all()
    items.extend(
        FinanceReviewItem(
            kind="document",
            source_id=str(document.id),
            title=document.supplier_name or document.description or "Dokument finansowy",
            reason="Dokument czeka na zatwierdzenie.",
            due_date=document.due_date,
            href=f"/finances/documents?bill={document.id}",
        )
        for document in documents
    )
    batches = (
        await db.scalars(
            select(ImportBatch)
            .where(
                ImportBatch.user_id == user_id,
                ImportBatch.archived_at.is_(None),
                ImportBatch.commit_state.in_(["not_committed", "partial"]),
            )
            .order_by(ImportBatch.created_at.desc(), ImportBatch.id)
            .limit(13)
        )
    ).all()
    items.extend(
        FinanceReviewItem(
            kind="import",
            source_id=str(batch.id),
            title="Import bankowy",
            reason="Import wymaga przejrzenia lub dokończenia.",
            href=f"/finances/imports/{batch.id}",
        )
        for batch in batches
    )
    priority = {"payment": 0, "document": 1, "import": 2}
    items.sort(key=lambda item: (priority[item.kind], item.due_date or date.max, item.source_id))
    return FinanceReviewQueue(items=items[:12], truncated=len(items) > 12)
