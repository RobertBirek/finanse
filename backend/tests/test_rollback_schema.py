"""The retained compatibility image must never start on an unreviewed schema."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import rollback_schema
from app.main import app, lifespan
from app.worker import require_compatibility_schema


@pytest.mark.parametrize(
    "revisions,allowed",
    [
        (["f2a3b4c5d6e7"], True),
        ([], False),
        (["f1a2b3c4d5e6"], False),
        (["f2a3b4c5d6e7", "other"], False),
    ],
)
async def test_schema_gate_reads_exact_single_revision(monkeypatch, revisions, allowed):
    session = SimpleNamespace(
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: revisions))
    )

    @asynccontextmanager
    async def factory():
        yield session

    monkeypatch.setattr(rollback_schema.database, "async_session_factory", factory)
    if allowed:
        await rollback_schema.require_rollback_schema()
    else:
        with pytest.raises(RuntimeError, match="exact reviewed schema"):
            await rollback_schema.require_rollback_schema()


async def test_api_and_worker_refuse_before_startup_side_effects(monkeypatch):
    refusal = AsyncMock(side_effect=RuntimeError("schema refused"))
    monkeypatch.setattr(rollback_schema, "require_rollback_schema", refusal)
    with pytest.raises(RuntimeError, match="schema refused"):
        async with lifespan(app):
            pytest.fail("must not start API")
    with pytest.raises(RuntimeError, match="schema refused"):
        await require_compatibility_schema({})
    assert refusal.await_count == 2
