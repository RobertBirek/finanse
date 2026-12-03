from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.finance import monthly_comparison as reports


@pytest.mark.asyncio
async def test_comparison_wraps_year_and_does_not_invent_percentage(monkeypatch):
    summary = AsyncMock(return_value=SimpleNamespace(
        income_total_pln=100, expense_total_pln=0, net_total_pln=100,
    ))
    monkeypatch.setattr(reports, "get_financial_summary", summary)
    monkeypatch.setattr(reports, "get_category_summary", AsyncMock(return_value=SimpleNamespace(categories=[])))
    owner = uuid4()
    result = await reports.monthly_comparison(None, owner, 1, 2027)
    assert [(row.year, row.month) for row in result.trend] == [
        (2026, 8), (2026, 9), (2026, 10), (2026, 11), (2026, 12), (2027, 1),
    ]
    assert result.previous.month == 12
    assert result.current.month == 1
    assert result.expense_delta_percent is None
    assert all(call.args[1] == owner for call in summary.call_args_list)
