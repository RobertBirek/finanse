"""Owned account/category mutations and serialized category hierarchy edits."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.document_guards import guard_bill_account_change, lock_document_mutations
from app.finance.models import (
    Account,
    BalanceReconciliationRecord,
    Category,
    CategoryBudget,
    ConditionalRecurringObligation,
    LoanAgreement,
    Posting,
    ScheduledFinanceItem,
)
from app.finance.queries import get_account, lock_accounts
from app.finance.schemas import AccountCreate, AccountUpdate, CategoryCreate, CategoryUpdate

SUPPORTED_CURRENCIES = {"PLN", "EUR", "USD"}


async def create_account(db: AsyncSession, user_id: uuid.UUID, data: AccountCreate) -> Account:
    from app.finance.opening_balances import initialize_opening_balance, opening_values

    currency = data.currency.upper()
    if currency not in SUPPORTED_CURRENCIES:
        raise ValueError("Unsupported currency")
    opening_values(currency, data.opening_balance)
    await lock_document_mutations(db, user_id)
    async with db.begin_nested():
        account = Account(
            user_id=user_id,
            **data.model_dump(exclude={"currency", "credit_card", "opening_balance"}),
            currency=currency,
        )
        db.add(account)
        await db.flush()
        if data.credit_card is not None:
            from app.finance.credit_cards import save_config

            await save_config(db, user_id, account.id, data.credit_card)
        await initialize_opening_balance(db, user_id, account, data.opening_balance)
    result = await get_account(db, user_id, account.id)
    assert result is not None
    return result


async def update_account(
    db: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID, data: AccountUpdate
) -> Account | None:
    if data.credit_card is not None:
        async with db.begin_nested():
            return await _update_account(db, user_id, account_id, data)
    return await _update_account(db, user_id, account_id, data)


async def _update_account(
    db: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID, data: AccountUpdate
) -> Account | None:
    # Categorization approves a snapshot of this account's full mapped state.
    # Serialize all account edits with it before any account/ledger row locks.
    await lock_document_mutations(db, user_id)
    update_data = data.model_dump(exclude_unset=True, exclude={"credit_card"})
    from app.finance.person_guards import guard_person_reference_account_change

    await guard_person_reference_account_change(db, user_id, account_id, update_data)
    if data.credit_card is not None or data.type == "credit_card":
        from app.finance.allegro_pay_models import AllegroPayProfile

        if await db.scalar(
            select(AllegroPayProfile.id).where(
                AllegroPayProfile.user_id == user_id, AllegroPayProfile.account_id == account_id
            )
        ):
            raise ValueError("Konto jest powiązane z Allegro Pay")
    if "currency" in update_data:
        existing = await get_account(db, user_id, account_id)
        if existing is not None and update_data["currency"] != existing.currency:
            await guard_bill_account_change(
                db, user_id, account_id, {"currency": update_data["currency"]}
            )
    if (
        "currency" in update_data
        or "is_active" in update_data
        or "is_budget_account" in update_data
        or data.credit_card is not None
        or data.type == "credit_card"
    ):
        await lock_accounts(db, user_id, {account_id}, exclusive=True)
    account = await get_account(db, user_id, account_id)
    if account is None:
        return None
    if (
        ("is_active" in update_data and update_data["is_active"] is False)
        or ("is_budget_account" in update_data and update_data["is_budget_account"] is False)
    ) and await db.scalar(
        select(ConditionalRecurringObligation.id)
        .where(
            (ConditionalRecurringObligation.primary_account_id == account_id)
            | (ConditionalRecurringObligation.fallback_account_id == account_id)
        )
        .limit(1)
    ):
        raise ValueError(
            "Account is referenced by a conditional obligation; remove the obligation first"
        )
    from app.finance.credit_card_models import CreditCard

    configured = await db.scalar(select(CreditCard.id).where(CreditCard.account_id == account_id))
    if configured and (
        ("currency" in update_data and update_data["currency"] != "PLN")
        or ("type" in update_data and update_data["type"] != "credit_card")
    ):
        raise ValueError("Configured credit card currency/type is locked")
    target_type = update_data.get("type", account.type)
    if data.credit_card is not None and target_type != "credit_card":
        raise ValueError("Card settings require the credit_card account type")
    if target_type == "credit_card" and not configured and data.credit_card is None:
        raise ValueError("Credit card settings are required")
    if (
        "currency" in update_data
        and update_data["currency"] != account.currency
        and not account.can_change_currency
    ):
        raise ValueError("Account currency is locked by history, schedules or import links")
    for key, value in update_data.items():
        setattr(account, key, value)
    await db.flush()
    if data.credit_card is not None:
        from app.finance.credit_cards import save_config

        await save_config(db, user_id, account_id, data.credit_card)
    return account


async def delete_account(db: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID) -> bool:
    await lock_document_mutations(db, user_id)
    from app.finance.person_guards import guard_person_reference_account_change

    await guard_person_reference_account_change(db, user_id, account_id, {"delete": True})
    await guard_bill_account_change(db, user_id, account_id, {"delete": True})
    account = await get_account(db, user_id, account_id)
    if account is None:
        return False
    from app.finance.credit_card_models import CreditCard

    if await db.scalar(select(CreditCard.id).where(CreditCard.account_id == account_id)):
        raise ValueError("Configured credit card has records; deactivate it instead")
    if await db.scalar(select(BalanceReconciliationRecord.id).where(
        BalanceReconciliationRecord.user_id == user_id,
        BalanceReconciliationRecord.account_id == account_id,
    ).limit(1)):
        raise ValueError("Account has records; deactivate it instead of deleting")
    posting = await db.execute(select(Posting.id).where(Posting.account_id == account_id).limit(1))
    scheduled = await db.execute(
        select(ScheduledFinanceItem.id)
        .where(ScheduledFinanceItem.account_id == account_id)
        .limit(1)
    )
    conditional_obligation = await db.execute(
        select(ConditionalRecurringObligation.id)
        .where(
            (ConditionalRecurringObligation.primary_account_id == account_id)
            | (ConditionalRecurringObligation.fallback_account_id == account_id)
        )
        .limit(1)
    )
    loan = await db.execute(
        select(LoanAgreement.id)
        .where(
            (LoanAgreement.account_id == account_id)
            | (LoanAgreement.payment_account_id == account_id)
        )
        .limit(1)
    )
    if (
        posting.first() is not None
        or scheduled.first() is not None
        or conditional_obligation.first() is not None
        or loan.first() is not None
    ):
        raise ValueError("Account has records; deactivate it instead of deleting")
    await db.delete(account)
    await db.flush()
    return True


async def _validate_category_parent(
    db: AsyncSession,
    user_id: uuid.UUID,
    parent_id: uuid.UUID | None,
    category_type: str,
    category_id: uuid.UUID | None = None,
) -> None:
    # Serialize hierarchy edits so concurrent reparenting cannot introduce a cycle.
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"category-tree:{user_id}"))))
    visited = {category_id} if category_id is not None else set()
    while parent_id is not None:
        if parent_id in visited:
            raise ValueError("Category hierarchy cannot contain cycles")
        visited.add(parent_id)
        parent = (
            await db.execute(
                select(Category)
                .where(Category.id == parent_id, Category.user_id == user_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if parent is None:
            raise ValueError("Parent category not found")
        if parent.source == "opening_balance":
            raise ValueError("Techniczna kategoria BO jest chroniona.")
        if parent.type != category_type:
            raise ValueError("Parent category type must match category type")
        parent_id = parent.parent_id


async def create_category(db: AsyncSession, user_id: uuid.UUID, data: CategoryCreate) -> Category:
    await _validate_category_parent(db, user_id, data.parent_id, data.type)
    category = Category(user_id=user_id, **data.model_dump())
    db.add(category)
    await db.flush()
    return category


async def get_categories(db: AsyncSession, user_id: uuid.UUID) -> list[Category]:
    result = await db.execute(
        select(Category)
        .where(Category.user_id == user_id, Category.source != "opening_balance")
        .order_by(Category.name)
    )
    return list(result.scalars().all())


async def update_category(
    db: AsyncSession, user_id: uuid.UUID, category_id: uuid.UUID, data: CategoryUpdate
) -> Category | None:
    result = await db.execute(
        select(Category).where(Category.id == category_id, Category.user_id == user_id)
    )
    category = result.scalar_one_or_none()
    if category is None:
        return None
    if category.source == "opening_balance":
        raise ValueError("Techniczna kategoria BO jest chroniona.")
    update_data = data.model_dump(exclude_unset=True)
    if any(update_data.get(key, True) is None for key in ("name", "type", "is_active")):
        raise ValueError("Category name, type and is_active cannot be null")
    await _validate_category_parent(
        db,
        user_id,
        update_data.get("parent_id", category.parent_id),
        update_data.get("type", category.type),
        category.id,
    )
    if "type" in update_data and update_data["type"] != category.type:
        child = (
            await db.execute(
                select(Category.id)
                .where(Category.parent_id == category.id, Category.type != update_data["type"])
                .limit(1)
            )
        ).first()
        used = (
            await db.execute(select(Posting.id).where(Posting.category_id == category.id).limit(1))
        ).first()
        if child is not None or used is not None:
            raise ValueError("Cannot change the type of a category with children or postings")
    for key, value in update_data.items():
        setattr(category, key, value)
    await db.flush()
    return category


async def delete_category(db: AsyncSession, user_id: uuid.UUID, category_id: uuid.UUID) -> bool:
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"category-tree:{user_id}"))))
    result = await db.execute(
        select(Category)
        .where(Category.id == category_id, Category.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    category = result.scalar_one_or_none()
    if category is None:
        return False
    if category.source == "opening_balance":
        raise ValueError("Techniczna kategoria BO jest chroniona.")
    from app.finance.models import FinancialDocument

    bill = await db.execute(
        select(FinancialDocument.id)
        .where(FinancialDocument.user_id == user_id, FinancialDocument.category_id == category_id)
        .limit(1)
    )
    posting = await db.execute(
        select(Posting.id).where(Posting.category_id == category_id).limit(1)
    )
    scheduled = await db.execute(
        select(ScheduledFinanceItem.id)
        .where(ScheduledFinanceItem.category_id == category_id)
        .limit(1)
    )
    budget = await db.execute(
        select(CategoryBudget.id).where(CategoryBudget.category_id == category_id).limit(1)
    )
    child = await db.execute(select(Category.id).where(Category.parent_id == category_id).limit(1))
    from app.finance.rule_models import (
        TransactionCategorizationRule,
        TransactionCategorizationSettings,
    )

    rule_ref = await db.execute(
        select(TransactionCategorizationRule.id)
        .where(
            (TransactionCategorizationRule.target_category_id == category_id)
            | (TransactionCategorizationRule.approved_for_uncategorized_category_id == category_id)
        )
        .limit(1)
    )
    marker_ref = await db.execute(
        select(TransactionCategorizationSettings.id)
        .where(TransactionCategorizationSettings.uncategorized_category_id == category_id)
        .limit(1)
    )
    from app.finance.suggestion_models import CategorizationProposalItem

    proposal_ref = await db.execute(
        select(CategorizationProposalItem.id)
        .where(CategorizationProposalItem.target_category_id == category_id)
        .limit(1)
    )
    from app.finance.receipt_models import ReceiptItemLine

    item_ref = await db.execute(
        select(ReceiptItemLine.id).where(ReceiptItemLine.category_id == category_id).limit(1)
    )
    if any(
        result.first() is not None
        for result in (
            posting,
            scheduled,
            budget,
            child,
            bill,
            rule_ref,
            marker_ref,
            proposal_ref,
            item_ref,
        )
    ):
        raise ValueError("Category has records; deactivate it instead of deleting")
    await db.delete(category)
    await db.flush()
    return True
