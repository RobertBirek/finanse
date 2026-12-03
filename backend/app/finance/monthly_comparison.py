"""Monthly reports reuse the ledger's purchase-date and account scope."""
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.reporting import get_category_summary, get_financial_summary


class MonthlyTotals(BaseModel):
    month: int
    year: int
    income_pln: int
    expense_pln: int
    net_pln: int


class CategoryDelta(BaseModel):
    category_id: UUID
    name: str
    current_pln: int
    previous_pln: int
    delta_pln: int


class MonthlyComparison(BaseModel):
    current: MonthlyTotals
    previous: MonthlyTotals
    expense_delta_pln: int
    expense_delta_percent: float | None
    trend: list[MonthlyTotals]
    categories: list[CategoryDelta]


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
    current_categories = await get_category_summary(db, owner, month=current.month, year=current.year)
    previous_categories = await get_category_summary(db, owner, month=previous.month, year=previous.year)
    current_by_id = {item.category_id: item for item in current_categories.categories}
    previous_by_id = {item.category_id: item for item in previous_categories.categories}
    categories = []
    for category_id in current_by_id.keys() | previous_by_id.keys():
        now = current_by_id.get(category_id)
        before = previous_by_id.get(category_id)
        category = now if now is not None else before
        assert category is not None
        current_amount = now.total_pln if now else 0
        previous_amount = before.total_pln if before else 0
        categories.append(CategoryDelta(
            category_id=category_id, name=category.name,
            current_pln=current_amount, previous_pln=previous_amount,
            delta_pln=current_amount - previous_amount,
        ))
    categories.sort(key=lambda item: (-abs(item.delta_pln), item.name.casefold(), str(item.category_id)))
    return MonthlyComparison(
        current=current, previous=previous, expense_delta_pln=delta,
        expense_delta_percent=delta * 100 / previous.expense_pln if previous.expense_pln else None,
        trend=trend[:6], categories=categories,
    )
