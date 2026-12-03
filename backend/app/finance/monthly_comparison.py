"""Monthly reports reuse the ledger's purchase-date and account scope."""
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.reporting import get_financial_summary


class MonthlyTotals(BaseModel):
    month: int
    year: int
    income_pln: int
    expense_pln: int
    net_pln: int


class MonthlyComparison(BaseModel):
    current: MonthlyTotals
    previous: MonthlyTotals
    expense_delta_pln: int
    expense_delta_percent: float | None
    trend: list[MonthlyTotals]


async def monthly_comparison(
    db: AsyncSession, owner: UUID, month: int, year: int
) -> MonthlyComparison:
    trend = []
    for offset in range(5, -1, -1):
        index = year * 12 + month - 1 - offset
        y, m = divmod(index, 12)
        # Keep calls serial because they share one AsyncSession.
        summary = await get_financial_summary(db, owner, month=m + 1, year=y)
        trend.append(MonthlyTotals(
            month=m + 1, year=y, income_pln=summary.income_total_pln,
            expense_pln=summary.expense_total_pln, net_pln=summary.net_total_pln,
        ))
    current, previous = trend[5], trend[4]
    delta = current.expense_pln - previous.expense_pln
    return MonthlyComparison(
        current=current, previous=previous, expense_delta_pln=delta,
        expense_delta_percent=delta * 100 / previous.expense_pln if previous.expense_pln else None,
        trend=trend[:6],
    )
