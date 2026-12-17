from datetime import date

import pytest

from app.finance.loan_payment_dates import payment_dates


@pytest.mark.parametrize(
    ("due", "first", "last"),
    [
        ("2026-03-16", "2026-03-16", "2026-03-16"),
        ("2026-03-15", "2026-03-13", "2026-03-16"),
        ("2026-04-06", "2026-04-03", "2026-04-07"),
        ("2026-06-04", "2026-06-03", "2026-06-05"),
        ("2024-12-24", "2024-12-24", "2024-12-24"),
        ("2025-12-25", "2025-12-23", "2025-12-29"),
        ("2026-01-01", "2025-12-31", "2026-01-02"),
    ],
)
def test_polish_payment_window(due: str, first: str, last: str) -> None:
    days = payment_dates(date.fromisoformat(due))
    assert min(days) == date.fromisoformat(first)
    assert max(days) == date.fromisoformat(last)
    assert len(days) == (max(days) - min(days)).days + 1
