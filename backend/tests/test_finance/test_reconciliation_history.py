from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.finance.reconciliation_history import ledger_snapshot, reconciliation_history


@pytest.mark.asyncio
async def test_fingerprint_detects_changes_even_when_net_balance_is_unchanged():
    owner, account, first, second = uuid4(), uuid4(), uuid4(), uuid4()
    day = date(2026, 12, 3)
    db = SimpleNamespace(execute=AsyncMock(return_value=MagicMock()))
    db.execute.return_value.all.return_value = [(first, "credit", 100, day)]
    balance, fingerprint = await ledger_snapshot(db, owner, account, day)
    db.execute.return_value.all.return_value = [(second, "credit", 100, day)]
    new_balance, new_fingerprint = await ledger_snapshot(db, owner, account, day)
    assert balance == new_balance == 100
    assert fingerprint != new_fingerprint


@pytest.mark.asyncio
async def test_history_refuses_unknown_account():
    db = SimpleNamespace(scalar=AsyncMock(return_value=None), scalars=AsyncMock())
    assert await reconciliation_history(db, uuid4(), uuid4()) is None
    db.scalars.assert_not_called()
