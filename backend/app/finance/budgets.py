"""Owned category budgets and monthly budget utilization."""

import uuid
from datetime import date

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import log_event
from app.finance.dates import _local_today, _month_bounds
from app.finance.document_guards import lock_document_mutations
from app.finance.entities import get_categories
from app.finance.models import (
    Account,
    BudgetHistoryStart,
    Category,
    CategoryBudget,
    CategoryBudgetVersion,
    FinancialTransaction,
    Posting,
    TransactionDateMetadata,
)
from app.finance.schemas import (
    BudgetStatusItem,
    BudgetStatusResponse,
    CategoryBudgetCreate,
    CategoryBudgetResponse,
    CategoryBudgetUpdate,
)
from app.finance.transaction_dates import purchase_date_expression


def category_descendants(
    children_by_parent: dict[uuid.UUID, list[uuid.UUID]], category_id: uuid.UUID
) -> set[uuid.UUID]:
    result: set[uuid.UUID] = set()
    stack = list(children_by_parent.get(category_id, []))
    while stack:
        child = stack.pop()
        if child in result:
            continue
        result.add(child)
        stack.extend(children_by_parent.get(child, []))
    return result


async def _require_expense_category(
    db: AsyncSession, user_id: uuid.UUID, category_id: uuid.UUID
) -> Category:
    result = await db.execute(
        select(Category).where(Category.id == category_id, Category.user_id == user_id)
    )
    category = result.scalar_one_or_none()
    if category is None:
        raise ValueError("Budget category not found")
    if category.type != "expense":
        raise ValueError("Budget category must be an expense category")
    if not category.is_active:
        raise ValueError("Budget category is inactive")
    return category


def _effective_month(value: date | None) -> date:
    month = value or _local_today().replace(day=1)
    if month.day != 1:
        raise ValueError("Effective month must be the first day of a month")
    return month


async def _write_budget_version(
    db: AsyncSession, budget: CategoryBudget, month: date, amount: int | None
) -> None:
    history_start = await db.scalar(select(BudgetHistoryStart.effective_month))
    if history_start is None or month < history_start:
        raise ValueError("Brak historii limitów dla wybranego miesiąca")
    version = await db.scalar(select(CategoryBudgetVersion).where(
        CategoryBudgetVersion.budget_id == budget.id,
        CategoryBudgetVersion.user_id == budget.user_id,
        CategoryBudgetVersion.effective_month == month,
    ))
    if version is None:
        db.add(CategoryBudgetVersion(
            budget_id=budget.id, user_id=budget.user_id,
            effective_month=month, amount_pln=amount,
        ))
    else:
        version.amount_pln = amount
    await db.flush()


async def _budget_versions(db: AsyncSession, user_id: uuid.UUID, month: date):
    versions = await db.scalars(
        select(CategoryBudgetVersion)
        .where(CategoryBudgetVersion.user_id == user_id, CategoryBudgetVersion.effective_month <= month)
        .order_by(CategoryBudgetVersion.budget_id, CategoryBudgetVersion.effective_month.desc())
    )
    selected: dict[uuid.UUID, CategoryBudgetVersion] = {}
    for version in versions:
        selected.setdefault(version.budget_id, version)
    return selected


async def create_budget(
    db: AsyncSession, user_id: uuid.UUID, data: CategoryBudgetCreate
) -> CategoryBudget:
    await lock_document_mutations(db, user_id)
    await _require_expense_category(db, user_id, data.category_id)
    month = _effective_month(data.effective_month)
    budget = await db.scalar(select(CategoryBudget).where(
        CategoryBudget.user_id == user_id, CategoryBudget.category_id == data.category_id
    ).with_for_update())
    if budget is not None:
        latest = (await _budget_versions(db, user_id, month)).get(budget.id)
        if latest is not None and latest.amount_pln is not None:
            raise ValueError("Budget for this category already exists")
        budget.amount_pln = data.amount_pln
    else:
        budget = CategoryBudget(user_id=user_id, category_id=data.category_id, amount_pln=data.amount_pln)
        db.add(budget)
        await db.flush()
    await _write_budget_version(db, budget, month, data.amount_pln)
    await log_event(db, user_id, "category_budget", str(budget.id), "set_limit",
                    new_state={"effective_month": month.isoformat(), "amount_pln": data.amount_pln})
    return budget


async def get_budgets(db: AsyncSession, user_id: uuid.UUID, month: date | None = None) -> list[CategoryBudgetResponse]:
    budgets = (await db.scalars(select(CategoryBudget).where(CategoryBudget.user_id == user_id))).all()
    versions = await _budget_versions(db, user_id, _effective_month(month))
    result = []
    for budget in budgets:
        version = versions.get(budget.id)
        if version is not None and version.amount_pln is not None:
            result.append(CategoryBudgetResponse(
                id=budget.id, category_id=budget.category_id, amount_pln=version.amount_pln,
            ))
    return result


async def update_budget(
    db: AsyncSession, user_id: uuid.UUID, budget_id: uuid.UUID, data: CategoryBudgetUpdate
) -> CategoryBudget | None:
    await lock_document_mutations(db, user_id)
    budget = await db.scalar(select(CategoryBudget).where(
        CategoryBudget.id == budget_id, CategoryBudget.user_id == user_id
    ).with_for_update())
    if budget is None:
        return None
    month = _effective_month(data.effective_month)
    await _write_budget_version(db, budget, month, data.amount_pln)
    await log_event(db, user_id, "category_budget", str(budget.id), "set_limit",
                    new_state={"effective_month": month.isoformat(), "amount_pln": data.amount_pln})
    budget.amount_pln = data.amount_pln
    await db.flush()
    return budget


async def delete_budget(
    db: AsyncSession, user_id: uuid.UUID, budget_id: uuid.UUID, effective_month: date | None = None
) -> bool:
    await lock_document_mutations(db, user_id)
    budget = await db.scalar(select(CategoryBudget).where(
        CategoryBudget.id == budget_id, CategoryBudget.user_id == user_id
    ).with_for_update())
    if budget is None:
        return False
    month = _effective_month(effective_month)
    await _write_budget_version(db, budget, month, None)
    await log_event(db, user_id, "category_budget", str(budget.id), "end_limit",
                    new_state={"effective_month": month.isoformat()})
    return True


async def get_budget_status(
    db: AsyncSession, user_id: uuid.UUID, month: int | None = None, year: int | None = None
) -> BudgetStatusResponse:
    selected_month, selected_year, month_start, month_end = _month_bounds(month, year)

    history_start = await db.scalar(select(BudgetHistoryStart.effective_month))
    history_available = history_start is not None and month_start >= history_start
    all_budgets = (await db.scalars(select(CategoryBudget).where(CategoryBudget.user_id == user_id))).all()
    versions = await _budget_versions(db, user_id, month_start)
    budgets = [(budget, versions[budget.id].amount_pln) for budget in all_budgets
               if budget.id in versions and versions[budget.id].amount_pln is not None]
    if not budgets:
        return BudgetStatusResponse(month=selected_month, year=selected_year, items=[], history_available=history_available)

    categories = await get_categories(db, user_id)
    category_by_id = {category.id: category for category in categories}

    children_by_parent: dict[uuid.UUID, list[uuid.UUID]] = {}
    for category in categories:
        if category.parent_id is not None:
            children_by_parent.setdefault(category.parent_id, []).append(category.id)

    account_posting = aliased(Posting)
    spend_result = await db.execute(
        select(
            Posting.category_id,
            func.sum(
                case(
                    (Posting.direction == "credit", Posting.base_amount_pln),
                    else_=-Posting.base_amount_pln,
                )
            ).label("spent"),
        )
        .join(Category, Category.id == Posting.category_id)
        .join(FinancialTransaction, Posting.transaction_id == FinancialTransaction.id)
        .join(
            account_posting,
            (account_posting.transaction_id == FinancialTransaction.id)
            & account_posting.account_id.is_not(None)
            & account_posting.category_id.is_(None),
        )
        .join(Account, Account.id == account_posting.account_id)
        .outerjoin(
            TransactionDateMetadata,
            (TransactionDateMetadata.transaction_id == FinancialTransaction.id)
            & (TransactionDateMetadata.user_id == FinancialTransaction.user_id),
        )
        .where(
            FinancialTransaction.user_id == user_id,
            FinancialTransaction.type.in_(["income", "expense"]),
            Category.type == "expense",
            Category.user_id == user_id,
            purchase_date_expression() >= month_start,
            purchase_date_expression() < month_end,
            Posting.account_id.is_(None),
            Posting.category_id.is_not(None),
            Account.is_budget_account.is_(True),
        )
        .group_by(Posting.category_id)
    )
    spent_by_category = {category_id: int(spent) for category_id, spent in spend_result.all()}

    items: list[BudgetStatusItem] = []
    for budget, amount in budgets:
        assert amount is not None
        budget_category = category_by_id.get(budget.category_id)
        if budget_category is None:
            continue
        scope = category_descendants(children_by_parent, budget_category.id) | {budget_category.id}
        spent = sum(spent_by_category.get(category_id, 0) for category_id in scope)
        items.append(
            BudgetStatusItem(
                category_id=budget_category.id,
                name=budget_category.name,
                parent_id=budget_category.parent_id,
                budget_amount_pln=amount,
                spent_pln=spent,
                remaining_pln=amount - spent,
            )
        )

    items.sort(key=lambda item: item.name)
    budget_category_ids = {budget.category_id for budget, _ in budgets}
    aggregate_items = []
    for item in items:
        parent_id = item.parent_id
        has_budget_ancestor = False
        while parent_id is not None:
            if parent_id in budget_category_ids:
                has_budget_ancestor = True
                break
            parent = category_by_id.get(parent_id)
            parent_id = parent.parent_id if parent is not None else None
        if not has_budget_ancestor:
            aggregate_items.append(item)
    return BudgetStatusResponse(
        month=selected_month,
        year=selected_year,
        history_available=history_available,
        items=items,
        total_budget_pln=sum(item.budget_amount_pln for item in aggregate_items),
        total_spent_pln=sum(item.spent_pln for item in aggregate_items),
        remaining_pln=sum(item.remaining_pln for item in aggregate_items),
    )
