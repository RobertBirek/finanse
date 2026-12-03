from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.finance.imports.models import ImportBatch
from app.finance.models import FinancialDocument
from app.finance.review_queue import finance_review_queue
from tests.test_finance.test_bill_payments import create_owner

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_review_queue_reads_owned_open_sources_and_links_to_resolution(
    db_session, monkeypatch
):
    owner = await create_owner(db_session)
    other = await create_owner(db_session)
    draft = FinancialDocument(
        user_id=owner, review="draft", lifecycle="active", supplier_name="Test"
    )
    closed = FinancialDocument(user_id=owner, review="rejected", lifecycle="active")
    foreign = FinancialDocument(user_id=other, review="draft", lifecycle="active")
    batch = ImportBatch(user_id=owner, kind="statement", commit_state="partial")
    done = ImportBatch(user_id=owner, kind="statement", commit_state="committed")
    db_session.add_all([draft, closed, foreign, batch, done])
    await db_session.flush()
    forecast = AsyncMock(
        return_value=SimpleNamespace(
            suggestions=[
                SimpleNamespace(
                    source_key=str(uuid4()), name="Czynsz", status="match_uncertain", due_date=None
                )
            ]
        )
    )
    monkeypatch.setattr("app.finance.review_queue.get_cashflow_forecast", forecast)
    result = await finance_review_queue(db_session, owner)
    assert [item.kind for item in result.items] == ["payment", "document", "import"]
    assert result.items[1].href == f"/finances/documents?bill={draft.id}"
    assert result.items[2].href == f"/finances/imports/{batch.id}"
    assert not result.truncated
    forecast.assert_awaited_once_with(db_session, owner)
