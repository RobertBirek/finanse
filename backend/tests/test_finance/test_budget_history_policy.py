from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.finance.budgets import _effective_month, _write_budget_version


def test_effective_month_must_be_first_day():
    with pytest.raises(ValueError, match="first day"):
        _effective_month(date(2026, 12, 2))


@pytest.mark.asyncio
async def test_history_cannot_be_fabricated_before_deployment():
    db = SimpleNamespace(scalar=AsyncMock(return_value=date(2026, 12, 1)))
    budget = SimpleNamespace(id=uuid4(), user_id=uuid4())
    with pytest.raises(ValueError, match="Brak historii"):
        await _write_budget_version(db, budget, date(2026, 11, 1), 100)
    assert db.scalar.await_count == 1
