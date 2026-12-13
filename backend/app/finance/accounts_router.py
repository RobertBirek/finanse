import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.finance.annotation_reads import attach_annotations
from app.finance.balance_reconciliation import reconcile_balance
from app.finance.models import (
    BalanceReconciliationRecord,
    FinancialTransaction,
    Posting,
)
from app.finance.opening_balance_schemas import OpeningBalanceUpdate, OpeningBalanceView
from app.finance.opening_balances import update_opening_balance
from app.finance.queries import attach_transaction_history_metadata
from app.finance.reconciliation_history import reconciliation_history, save_reconciliation
from app.finance.rule_origin_reads import attach_assignment_origins
from app.finance.schemas import (
    AccountCreate,
    AccountResponse,
    AccountUpdate,
    BalanceReconciliationInput,
    BalanceReconciliationResponse,
    TransactionHistoryItem,
)
from app.finance.service import (
    create_account,
    delete_account,
    get_account,
    get_accounts,
    update_account,
)
from app.identity.models import User
from app.identity.router import get_current_user

router = APIRouter()


@router.get("/credit-cards")
async def list_credit_cards(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from app.finance.credit_cards import list_summaries

    return await list_summaries(db, current_user.id)


@router.post("/accounts", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
async def create_account_endpoint(
    data: AccountCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        return await create_account(db, current_user.id, data)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.get("/accounts", response_model=list[AccountResponse])
async def list_accounts(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await get_accounts(db, current_user.id)


@router.get("/accounts/{account_id}", response_model=AccountResponse)
async def get_account_endpoint(
    account_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    account = await get_account(db, current_user.id, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    return account


@router.post(
    "/accounts/{account_id}/balance-reconciliation", response_model=BalanceReconciliationResponse
)
async def reconcile_balance_endpoint(
    account_id: uuid.UUID,
    data: BalanceReconciliationInput,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> BalanceReconciliationResponse:
    amount = int(data.statement_minor)
    if not -(2**63) <= amount < 2**63:
        raise HTTPException(status_code=422, detail="Saldo poza obsługiwanym zakresem")
    result = await reconcile_balance(db, current_user.id, account_id, data.day, amount)
    if result is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return result


class SavedBalanceReconciliation(BaseModel):
    id: uuid.UUID
    day: date
    currency: str
    ledger_minor: str
    statement_minor: str
    difference_minor: str
    created_at: datetime
    stale: bool


def _saved_reconciliation(record: BalanceReconciliationRecord, stale: bool) -> SavedBalanceReconciliation:
    return SavedBalanceReconciliation(
        id=record.id, day=record.day, currency=record.currency,
        ledger_minor=str(record.ledger_minor), statement_minor=str(record.statement_minor),
        difference_minor=str(record.statement_minor - record.ledger_minor),
        created_at=record.created_at, stale=stale,
    )


@router.post(
    "/accounts/{account_id}/balance-reconciliation/history",
    response_model=SavedBalanceReconciliation,
    status_code=status.HTTP_201_CREATED,
)
async def save_balance_reconciliation_endpoint(
    account_id: uuid.UUID,
    data: BalanceReconciliationInput,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SavedBalanceReconciliation:
    amount = int(data.statement_minor)
    if not -(2**63) <= amount < 2**63:
        raise HTTPException(status_code=422, detail="Saldo poza obsługiwanym zakresem")
    record = await save_reconciliation(db, current_user.id, account_id, data.day, amount)
    if record is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return _saved_reconciliation(record, stale=False)


@router.get(
    "/accounts/{account_id}/balance-reconciliation/history",
    response_model=list[SavedBalanceReconciliation],
)
async def balance_reconciliation_history_endpoint(
    account_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[SavedBalanceReconciliation]:
    records = await reconciliation_history(db, current_user.id, account_id)
    if records is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return [_saved_reconciliation(record, stale) for record, stale in records]


@router.put("/accounts/{account_id}/opening-balance", response_model=OpeningBalanceView)
async def update_account_opening_balance_endpoint(
    account_id: uuid.UUID,
    data: OpeningBalanceUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: Annotated[str, Header(min_length=1, max_length=255)],
) -> OpeningBalanceView:
    try:
        return await update_opening_balance(db, current_user.id, account_id, data, idempotency_key)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.patch("/accounts/{account_id}", response_model=AccountResponse)
async def update_account_endpoint(
    account_id: uuid.UUID,
    data: AccountUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        account = await update_account(db, current_user.id, account_id, data)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    await db.refresh(account)
    return account


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account_endpoint(
    account_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    try:
        deleted = await delete_account(db, current_user.id, account_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/accounts/{account_id}/transactions")
async def get_account_transactions(
    account_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    account = await get_account(db, current_user.id, account_id)
    if account is None:
        return JSONResponse(content={"detail": "Account not found"}, status_code=404)

    result = await db.execute(
        select(FinancialTransaction)
        .options(selectinload(FinancialTransaction.postings))
        .join(Posting, Posting.transaction_id == FinancialTransaction.id)
        .where(
            FinancialTransaction.user_id == current_user.id,
            Posting.account_id == account_id,
        )
        .order_by(FinancialTransaction.date.desc(), FinancialTransaction.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    txns = await attach_assignment_origins(
        db, current_user.id, list(result.unique().scalars().all())
    )
    await attach_annotations(db, current_user.id, txns)
    await attach_transaction_history_metadata(db, current_user.id, txns)

    return [TransactionHistoryItem.model_validate(t) for t in txns]
