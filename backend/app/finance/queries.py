"""Owned finance reads; no ledger mutations or commits in this module."""

import uuid

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.elements import ColumnElement

from app.finance.annotation_models import FinanceTag, TransactionAnnotation, TransactionTag
from app.finance.annotation_reads import attach_annotations
from app.finance.credit_card_models import CreditCard
from app.finance.models import (
    Account,
    ActualImportMapping,
    Category,
    ConditionalRecurringObligation,
    DocumentPaymentAllocation,
    FinancialTransaction,
    LoanAgreement,
    Posting,
    ScheduledFinanceItem,
    TransactionDateMetadata,
)
from app.finance.rule_origin_reads import attach_assignment_origins
from app.finance.schemas import TransactionSearch, TransactionSearchItem, TransactionSearchResponse
from app.finance.transaction_dates import purchase_date_expression
from app.work.models import Project


def _account_rows(user_id: uuid.UUID):
    balances = (
        select(
            Posting.account_id,
            func.sum(
                case(
                    (Posting.direction == "credit", Posting.base_amount_pln),
                    else_=-Posting.base_amount_pln,
                )
            ).label("balance"),
            func.sum(
                case(
                    (Posting.direction == "credit", Posting.source_amount),
                    else_=-Posting.source_amount,
                )
            ).label("balance_source"),
        )
        .join(Account, Account.id == Posting.account_id)
        .where(Account.user_id == user_id)
        .group_by(Posting.account_id)
        .subquery()
    )
    return (
        select(
            Account,
            CreditCard,
            func.coalesce(balances.c.balance, 0),
            func.coalesce(balances.c.balance_source, 0),
            (Account.source == "manual")
            & ~select(Posting.id).where(Posting.account_id == Account.id).exists()
            & ~select(ScheduledFinanceItem.id)
            .where(ScheduledFinanceItem.account_id == Account.id)
            .exists()
            & ~select(ConditionalRecurringObligation.id)
            .where(
                (ConditionalRecurringObligation.primary_account_id == Account.id)
                | (ConditionalRecurringObligation.fallback_account_id == Account.id)
            )
            .exists()
            & ~select(LoanAgreement.id)
            .where(
                (LoanAgreement.account_id == Account.id)
                | (LoanAgreement.payment_account_id == Account.id)
            )
            .exists()
            & ~select(CreditCard.id)
            .where(CreditCard.account_id == Account.id)
            .correlate(Account)
            .exists()
            & ~select(ActualImportMapping.id)
            .where(
                ActualImportMapping.user_id == Account.user_id,
                ActualImportMapping.entity_id == Account.id,
                ActualImportMapping.entity_type == "account",
            )
            .exists(),
        )
        .outerjoin(balances, balances.c.account_id == Account.id)
        .outerjoin(
            CreditCard,
            (CreditCard.account_id == Account.id) & (CreditCard.user_id == Account.user_id),
        )
        .where(Account.user_id == user_id)
    )


async def get_accounts(
    db: AsyncSession, user_id: uuid.UUID, *, include_opening: bool = True
) -> list[Account]:
    from app.finance.opening_balances import attach_opening_balances

    result = await db.execute(_account_rows(user_id).order_by(Account.name, Account.id))
    accounts = []
    for account, card, balance, balance_source, can_change_currency in result.all():
        account.credit_card = card
        account._balance = int(balance)
        account._balance_source = int(balance_source)
        account.can_change_currency = bool(can_change_currency)
        accounts.append(account)
    if include_opening:
        await attach_opening_balances(db, user_id, accounts)
    return accounts


async def get_account(
    db: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID
) -> Account | None:
    from app.finance.opening_balances import attach_opening_balances

    result = await db.execute(_account_rows(user_id).where(Account.id == account_id))
    row = result.one_or_none()
    if row is None:
        return None
    account, card, balance, balance_source, can_change_currency = row
    account.credit_card = card
    account._balance = int(balance)
    account._balance_source = int(balance_source)
    account.can_change_currency = bool(can_change_currency)
    await attach_opening_balances(db, user_id, [account])
    return account


async def lock_accounts(
    db: AsyncSession,
    user_id: uuid.UUID,
    account_ids: set[uuid.UUID],
    *,
    exclusive: bool = False,
) -> dict[uuid.UUID, Account]:
    """Serialize currency changes against first postings/plans until commit.

    Readers may share locks; currency changes require an exclusive lock. Refresh
    existing identity-map objects after waiting, and lock transfers in ID order.
    """
    result = await db.execute(
        select(Account)
        .where(Account.user_id == user_id, Account.id.in_(account_ids))
        .order_by(Account.id)
        .with_for_update(read=not exclusive)
        .execution_options(populate_existing=True)
    )
    return {account.id: account for account in result.scalars().all()}


async def attach_transaction_history_metadata(
    db: AsyncSession, user_id: uuid.UUID, transactions: list[FinancialTransaction]
) -> list[FinancialTransaction]:
    """Attach editor-consistent locks and verified navigation targets for one history page."""
    if not transactions:
        return transactions
    from app.finance.imports.models import ImportEvidence
    from app.finance.transaction_editor import ledger_editabilities

    transaction_ids = [transaction.id for transaction in transactions]
    decisions = await ledger_editabilities(db, user_id, transactions)
    import_rows = (
        await db.execute(
            select(
                ImportEvidence.transaction_id,
                ImportEvidence.id,
                ImportEvidence.batch_id,
                ImportEvidence.row_id,
                ImportEvidence.posting_id,
            )
            .where(
                ImportEvidence.user_id == user_id,
                ImportEvidence.transaction_id.in_(transaction_ids),
            )
            .order_by(ImportEvidence.transaction_id, ImportEvidence.batch_id)
        )
    ).all()
    imports_by_transaction: dict[
        uuid.UUID, set[tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]]
    ] = {}
    for transaction_id, evidence_id, batch_id, row_id, posting_id in import_rows:
        imports_by_transaction.setdefault(transaction_id, set()).add(
            (evidence_id, batch_id, row_id, posting_id)
        )
    document_rows = (
        await db.execute(
            select(Posting.transaction_id, DocumentPaymentAllocation.financial_document_id)
            .join(DocumentPaymentAllocation, DocumentPaymentAllocation.posting_id == Posting.id)
            .where(
                Posting.transaction_id.in_(transaction_ids),
                DocumentPaymentAllocation.user_id == user_id,
            )
            .order_by(Posting.transaction_id, DocumentPaymentAllocation.financial_document_id)
        )
    ).all()
    documents_by_transaction: dict[uuid.UUID, list[uuid.UUID]] = {}
    for transaction_id, document_id in document_rows:
        document_ids = documents_by_transaction.setdefault(transaction_id, [])
        if document_id not in document_ids:
            document_ids.append(document_id)
    for transaction in transactions:
        decision = decisions[transaction.id]
        imports = imports_by_transaction.get(transaction.id, set())
        batches = {batch_id for _, batch_id, _, _ in imports}
        transaction.__dict__["ledger_editable"] = decision.editable
        transaction.__dict__["ledger_lock_reason"] = decision.reason
        transaction.__dict__["import_batch_id"] = next(iter(batches)) if len(batches) == 1 else None
        transaction.__dict__["import_row_id"] = (
            next(iter(imports))[2] if len(imports) == 1 else None
        )
        transaction.__dict__["import_posting_id"] = (
            next(iter(imports))[3] if len(imports) == 1 else None
        )
        transaction.__dict__["import_evidence_id"] = (
            next(iter(imports))[0] if len(imports) == 1 else None
        )
        transaction.__dict__["financial_document_ids"] = documents_by_transaction.get(
            transaction.id, []
        )
    return transactions


async def get_transactions(
    db: AsyncSession,
    user_id: uuid.UUID,
    limit: int = 50,
    offset: int = 0,
    txn_type: str | None = None,
    project_id: uuid.UUID | None = None,
) -> list[FinancialTransaction]:
    stmt = (
        select(FinancialTransaction)
        .options(selectinload(FinancialTransaction.postings))
        .where(FinancialTransaction.user_id == user_id)
        .order_by(FinancialTransaction.date.desc(), FinancialTransaction.created_at.desc())
    )
    if txn_type:
        stmt = stmt.where(FinancialTransaction.type == txn_type)
    if project_id is not None:
        stmt = stmt.where(FinancialTransaction.project_id == project_id)

    stmt = stmt.limit(limit).offset(offset)
    result = await db.execute(stmt)
    transactions = list(result.scalars().all())
    return await attach_annotations(
        db, user_id, await attach_assignment_origins(db, user_id, transactions)
    )


async def search_transactions(
    db: AsyncSession, user_id: uuid.UUID, filters: TransactionSearch
) -> TransactionSearchResponse:
    """Search the complete owned ledger without joining/doubling posting rows.

    Amount bounds are absolute PLN minor units of one account posting (not the
    sum of both ledger sides). Currency/account/amount must match that same leg.
    """
    txn = FinancialTransaction
    account_leg: list[ColumnElement[bool]] = [Posting.account_id.is_not(None)]
    if filters.budget_accounts_only:
        account_leg.append(
            Posting.account_id.in_(
                select(Account.id).where(
                    Account.user_id == user_id, Account.is_budget_account.is_(True)
                )
            )
        )
    if filters.account_id:
        account_leg.append(Posting.account_id == filters.account_id)
    if filters.currency:
        account_leg.append(Posting.source_currency == filters.currency)
    if filters.min_amount_pln is not None:
        account_leg.append(func.abs(Posting.base_amount_pln) >= filters.min_amount_pln)
    if filters.max_amount_pln is not None:
        account_leg.append(func.abs(Posting.base_amount_pln) <= filters.max_amount_pln)
    conditions = [
        txn.user_id == user_id,
        select(Posting.id).where(Posting.transaction_id == txn.id, *account_leg).exists(),
    ]
    category_amount: ColumnElement[int] | None = None
    if filters.category_id:
        category_ids = select(Category.id).where(
            Category.id == filters.category_id, Category.user_id == user_id
        )
        if filters.include_descendants:
            descendants = category_ids.cte("category_descendants", recursive=True)
            descendants = descendants.union_all(
                select(Category.id).where(
                    Category.parent_id == descendants.c.id, Category.user_id == user_id
                )
            )
            category_ids = select(descendants.c.id)
        conditions.append(
            select(Posting.id)
            .where(
                Posting.transaction_id == txn.id,
                Posting.category_id.in_(category_ids),
            )
            .exists()
        )
        category_amount = (
            select(
                func.sum(
                    case(
                        (
                            (Category.type == "income") & (Posting.direction == "debit"),
                            Posting.base_amount_pln,
                        ),
                        (
                            (Category.type == "expense") & (Posting.direction == "credit"),
                            Posting.base_amount_pln,
                        ),
                        else_=-Posting.base_amount_pln,
                    )
                )
            )
            .select_from(Posting)
            .join(Category, Category.id == Posting.category_id)
            .where(
                Posting.transaction_id == txn.id,
                Posting.account_id.is_(None),
                Posting.category_id.in_(category_ids),
            )
            .scalar_subquery()
        )
    count_stmt = select(func.count()).select_from(txn)
    rows_stmt = select(txn).options(selectinload(txn.postings))
    if category_amount is not None:
        rows_stmt = rows_stmt.add_columns(category_amount)
    date_expression = txn.date.expression
    if filters.date_basis == "purchase":
        date_join = (TransactionDateMetadata.transaction_id == txn.id) & (
            TransactionDateMetadata.user_id == txn.user_id
        )
        count_stmt = count_stmt.outerjoin(TransactionDateMetadata, date_join)
        rows_stmt = rows_stmt.outerjoin(TransactionDateMetadata, date_join)
        date_expression = purchase_date_expression()
    if filters.date_from:
        conditions.append(date_expression >= filters.date_from)
    if filters.date_to:
        conditions.append(date_expression <= filters.date_to)
    if filters.type:
        conditions.append(txn.type == filters.type)
    if filters.q:
        # autoescape treats user %, _ and / literally; values remain bound parameters.
        conditions.append(
            or_(
                txn.description.icontains(filters.q, autoescape=True),
                select(TransactionAnnotation.id)
                .where(
                    TransactionAnnotation.transaction_id == txn.id,
                    TransactionAnnotation.user_id == user_id,
                    or_(
                        TransactionAnnotation.display_description.icontains(
                            filters.q, autoescape=True
                        ),
                        TransactionAnnotation.note.icontains(filters.q, autoescape=True),
                    ),
                )
                .exists(),
                select(TransactionTag.id)
                .join(
                    FinanceTag,
                    (FinanceTag.id == TransactionTag.tag_id)
                    & (FinanceTag.user_id == TransactionTag.user_id),
                )
                .where(
                    TransactionTag.transaction_id == txn.id,
                    TransactionTag.user_id == user_id,
                    FinanceTag.name.icontains(filters.q, autoescape=True),
                )
                .exists(),
                select(Project.id)
                .where(
                    Project.id == txn.project_id,
                    Project.user_id == user_id,
                    Project.name.icontains(filters.q, autoescape=True),
                )
                .exists(),
                select(Posting.id)
                .join(Account, Posting.account_id == Account.id)
                .where(
                    Posting.transaction_id == txn.id,
                    Account.user_id == user_id,
                    Account.name.icontains(filters.q, autoescape=True),
                )
                .exists(),
                select(Posting.id)
                .join(Category, Posting.category_id == Category.id)
                .where(
                    Posting.transaction_id == txn.id,
                    Category.user_id == user_id,
                    Category.name.icontains(filters.q, autoescape=True),
                )
                .exists(),
            )
        )
    total = await db.scalar(count_stmt.where(*conditions))
    result = await db.execute(
        rows_stmt.where(*conditions)
        .order_by(date_expression.desc(), txn.created_at.desc(), txn.id.desc())
        .limit(filters.limit)
        .offset(filters.offset)
    )
    rows = result.all()
    amount_by_id = (
        {row[0].id: int(row[1]) for row in rows if row[1] is not None}
        if category_amount is not None
        else {}
    )
    transactions = await attach_transaction_history_metadata(db, user_id, [row[0] for row in rows])
    transactions = await attach_annotations(
        db,
        user_id,
        await attach_assignment_origins(db, user_id, transactions),
    )
    return TransactionSearchResponse(
        items=[
            TransactionSearchItem.model_validate(transaction).model_copy(
                update={"matched_category_amount_pln": amount_by_id.get(transaction.id)}
            )
            for transaction in transactions
        ],
        total=total or 0,
        limit=filters.limit,
        offset=filters.offset,
    )


async def get_transaction(
    db: AsyncSession, user_id: uuid.UUID, transaction_id: uuid.UUID
) -> FinancialTransaction | None:
    result = await db.execute(
        select(FinancialTransaction)
        .options(selectinload(FinancialTransaction.postings))
        .where(FinancialTransaction.id == transaction_id, FinancialTransaction.user_id == user_id)
    )
    txn = result.scalar_one_or_none()
    if txn is not None:
        await attach_assignment_origins(db, user_id, [txn])
        await attach_annotations(db, user_id, [txn])
    return txn
