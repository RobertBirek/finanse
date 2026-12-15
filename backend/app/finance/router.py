import uuid
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.finance.accounts_router import router as accounts_router
from app.finance.allegro_pay_router import router as allegro_pay_router
from app.finance.annotation_reads import attach_annotations
from app.finance.annotation_router import router as annotation_router
from app.finance.annotations import AnnotationError
from app.finance.bills_router import router as bills_router
from app.finance.budgets_router import router as budgets_router
from app.finance.cashflow import ScheduleConfirmationConflict
from app.finance.cashflow_projection import compare_windows
from app.finance.cashflow_scenario import (
    CashflowScenarioResult,
    FinanceScenarioInput,
    installment_payments,
    simulate_payments,
)
from app.finance.cashflow_schemas import CashflowWindow
from app.finance.categories_router import router as categories_router
from app.finance.categorization_context import digest
from app.finance.categorization_router import router as categorization_router
from app.finance.conditional_recurring_obligations import (
    ConditionalObligationImportError,
)
from app.finance.conditional_recurring_obligations import (
    create as create_conditional_recurring_obligation,
)
from app.finance.conditional_recurring_obligations import (
    create_from_import as create_conditional_recurring_obligation_from_import,
)
from app.finance.conditional_recurring_obligations import (
    delete as delete_conditional_recurring_obligation,
)
from app.finance.conditional_recurring_obligations import (
    list_for_owner as list_conditional_recurring_obligations,
)
from app.finance.conditional_recurring_obligations import (
    update as update_conditional_recurring_obligation,
)
from app.finance.credit_card_router import router as credit_card_router
from app.finance.credit_cards import CardConflict
from app.finance.dates import _local_today
from app.finance.document_guards import lock_document_mutations
from app.finance.import_router import router as import_router
from app.finance.loan_router import router as loan_router
from app.finance.manual_fx import transaction_fx_quote, valued_transaction
from app.finance.manual_refunds import create_manual_expense_refund
from app.finance.models import (
    FinanceCommandReceipt,
    FinancialTransaction,
)
from app.finance.nbp_rates import NbpRateProvider
from app.finance.person_router import router as person_router
from app.finance.proposals_router import router as proposals_router
from app.finance.receipt_read_router import router as receipt_read_router
from app.finance.receipt_router import router as receipt_router
from app.finance.recurring_resolution import (
    ResolutionCandidate,
    ResolutionInput,
    ResolutionView,
    candidates_for_occurrence,
    clear_resolution,
    list_resolutions,
    resolve_occurrence,
)
from app.finance.review_queue import FinanceReviewQueue, finance_review_queue
from app.finance.rule_router import router as rule_router
from app.finance.schemas import (
    CashflowForecastResponse,
    CategorySummaryResponse,
    ConditionalRecurringObligationCreate,
    ConditionalRecurringObligationFromImportCreate,
    ConditionalRecurringObligationResponse,
    ConditionalRecurringObligationUpdate,
    ExchangeCreate,
    ExpenseRefundCreate,
    FinanceSettingsResponse,
    FinanceSettingsUpdate,
    FinancialSummary,
    ManualFxTransactionCreate,
    ScheduledFinanceConfirmationRequest,
    ScheduledFinanceConfirmationResponse,
    ScheduledFinanceItemCreate,
    ScheduledFinanceItemResponse,
    ScheduledFinanceItemUpdate,
    TransactionCreate,
    TransactionDatesUpdate,
    TransactionEditorResponse,
    TransactionEditorUpdate,
    TransactionResponse,
    TransactionSearch,
    TransactionSearchResponse,
    TransactionUpdate,
)
from app.finance.service import (
    confirm_scheduled_item,
    create_exchange_transaction,
    create_scheduled_item,
    create_transaction,
    delete_scheduled_item,
    delete_transaction,
    get_cashflow_forecast,
    get_category_summary,
    get_financial_summary,
    get_or_create_finance_settings,
    get_scheduled_items,
    get_transaction,
    get_transactions,
    search_transactions,
    update_finance_settings,
    update_scheduled_item,
    update_transaction,
)
from app.finance.transaction_dates import TransactionDateError, set_transaction_dates
from app.finance.transaction_editor import TransactionEditorError, ledger_editability, update_editor
from app.identity.models import User
from app.identity.router import get_current_user

router = APIRouter()
router.include_router(annotation_router)
router.include_router(person_router)
router.include_router(import_router)
router.include_router(credit_card_router)
router.include_router(loan_router)
router.include_router(allegro_pay_router)
router.include_router(bills_router)
router.include_router(categorization_router)
router.include_router(rule_router)
router.include_router(proposals_router)
router.include_router(receipt_router)
router.include_router(receipt_read_router)
router.include_router(accounts_router)
router.include_router(categories_router)
router.include_router(budgets_router)


ManualTransactionKey = Annotated[str | None, Header(min_length=1, max_length=255)]


async def _post_manual_transaction(
    db: AsyncSession,
    owner: uuid.UUID,
    action: str,
    key: str | None,
    data: BaseModel,
    operation: Callable[[], Awaitable[FinancialTransaction]],
) -> TransactionResponse:
    request_hash = digest(data.model_dump(mode="json"))
    if key is not None:
        if not key.strip():
            raise ValueError("Nieprawidłowy klucz zapisu transakcji.")
        await lock_document_mutations(db, owner)
        receipt = await db.scalar(
            select(FinanceCommandReceipt).where(
                FinanceCommandReceipt.user_id == owner,
                FinanceCommandReceipt.action == action,
                FinanceCommandReceipt.key == key,
            )
        )
        if receipt is not None:
            if receipt.request_hash != request_hash:
                raise HTTPException(
                    status_code=409, detail="Klucz zapisu dotyczy innej transakcji."
                )
            return TransactionResponse.model_validate(receipt.response_json, by_name=True)

    transaction = (await attach_annotations(db, owner, [await operation()]))[0]
    response = TransactionResponse.model_validate(transaction)
    if key is not None:
        db.add(
            FinanceCommandReceipt(
                user_id=owner,
                action=action,
                key=key,
                request_hash=request_hash,
                entity_id=response.id,
                response_json=response.model_dump(mode="json"),
            )
        )
        await db.flush()
    return response


@router.get("/fx-rates/quote")
async def manual_fx_quote_endpoint(
    currency: Literal["EUR", "USD"],
    day: date,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict[str, str] | None:
    quote = await transaction_fx_quote(currency, day)
    return (
        {
            "rate": str(quote.rate),
            "effective_date": quote.effective_date.isoformat(),
            "source": quote.source,
        }
        if quote
        else None
    )


@router.post(
    "/transactions", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED
)
async def create_transaction_endpoint(
    data: ManualFxTransactionCreate | TransactionCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: ManualTransactionKey = None,
) -> TransactionResponse:
    async def create() -> FinancialTransaction:
        transaction = (
            await valued_transaction(data) if isinstance(data, ManualFxTransactionCreate) else data
        )
        return await create_transaction(db, current_user.id, transaction)

    try:
        return await _post_manual_transaction(
            db,
            current_user.id,
            "create_manual_transaction",
            idempotency_key,
            data,
            create,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.get("/transactions", response_model=list[TransactionResponse])
async def list_transactions(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    type: Annotated[str | None, Query()] = None,
    project_id: uuid.UUID | None = None,
):
    return await get_transactions(
        db, current_user.id, limit=limit, offset=offset, txn_type=type, project_id=project_id
    )


@router.get("/transactions/search", response_model=TransactionSearchResponse)
async def search_transactions_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: Annotated[str, Query(max_length=200)] = "",
    account_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    include_descendants: bool = False,
    budget_accounts_only: bool = False,
    date_basis: Literal["booking", "purchase"] = "booking",
    date_from: date | None = None,
    date_to: date | None = None,
    currency: Literal["PLN", "EUR", "USD"] | None = None,
    type: Literal["income", "expense", "transfer", "exchange"] | None = None,
    min_amount_pln: Annotated[int | None, Query(ge=0, le=9007199254740991)] = None,
    max_amount_pln: Annotated[int | None, Query(ge=0, le=9007199254740991)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000000)] = 0,
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Data od nie może być późniejsza niż data do")
    if (
        min_amount_pln is not None
        and max_amount_pln is not None
        and min_amount_pln > max_amount_pln
    ):
        raise HTTPException(status_code=422, detail="Kwota od nie może być większa niż kwota do")
    return await search_transactions(
        db,
        current_user.id,
        TransactionSearch(
            q=q,
            account_id=account_id,
            category_id=category_id,
            include_descendants=include_descendants,
            budget_accounts_only=budget_accounts_only,
            date_basis=date_basis,
            date_from=date_from,
            date_to=date_to,
            currency=currency,
            type=type,
            min_amount_pln=min_amount_pln,
            max_amount_pln=max_amount_pln,
            limit=limit,
            offset=offset,
        ),
    )


@router.post(
    "/transactions/exchange",
    response_model=TransactionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_exchange_endpoint(
    data: ExchangeCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: ManualTransactionKey = None,
) -> TransactionResponse:
    try:
        return await _post_manual_transaction(
            db,
            current_user.id,
            "create_manual_exchange",
            idempotency_key,
            data,
            lambda: create_exchange_transaction(db, current_user.id, data),
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.post(
    "/transactions/expense-refund",
    response_model=TransactionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_expense_refund_endpoint(
    data: ExpenseRefundCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: ManualTransactionKey = None,
) -> TransactionResponse:
    try:
        return await _post_manual_transaction(
            db,
            current_user.id,
            "create_manual_refund",
            idempotency_key,
            data,
            lambda: create_manual_expense_refund(db, current_user.id, data),
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/transactions/{transaction_id}", response_model=TransactionResponse)
async def get_transaction_endpoint(
    transaction_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    txn = await get_transaction(db, current_user.id, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return txn


@router.get("/transactions/{transaction_id}/editor", response_model=TransactionEditorResponse)
async def get_transaction_editor_endpoint(
    transaction_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TransactionEditorResponse:
    txn = await get_transaction(db, current_user.id, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    editability = await ledger_editability(db, current_user.id, txn)
    return TransactionEditorResponse(
        transaction=TransactionResponse.model_validate(txn),
        ledger_editable=editability.editable,
        ledger_lock_reason=editability.reason,
    )


@router.put("/transactions/{transaction_id}/editor", response_model=TransactionEditorResponse)
async def update_transaction_editor_endpoint(
    transaction_id: uuid.UUID,
    data: TransactionEditorUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TransactionEditorResponse | JSONResponse:
    try:
        txn, editability = await update_editor(
            db,
            current_user.id,
            transaction_id,
            data,
            annotation_idempotency_key=idempotency_key,
        )
        if txn is None:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found"
            )
        txn = await get_transaction(db, current_user.id, txn.id)
        assert txn is not None
        response = TransactionEditorResponse(
            transaction=TransactionResponse.model_validate(txn),
            ledger_editable=editability.editable,
            ledger_lock_reason=editability.reason,
        )
        await db.commit()
        return response
    except AnnotationError as error:
        await db.rollback()
        return JSONResponse(
            status_code=error.status, content={"code": error.code, "detail": str(error)}
        )
    except TransactionEditorError as error:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except ValueError as error:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error


@router.patch("/transactions/{transaction_id}", response_model=TransactionResponse)
async def update_transaction_endpoint(
    transaction_id: uuid.UUID,
    data: TransactionUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        txn = await update_transaction(db, current_user.id, transaction_id, data)
    except ValueError as e:
        code = (
            status.HTTP_409_CONFLICT
            if isinstance(e, (TransactionDateError, CardConflict))
            or "linked loan payment" in str(e)
            else status.HTTP_422_UNPROCESSABLE_ENTITY
        )
        raise HTTPException(status_code=code, detail=str(e))
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return (await attach_annotations(db, current_user.id, [txn]))[0]


@router.patch("/transactions/{transaction_id}/dates", response_model=TransactionResponse)
async def update_transaction_dates_endpoint(
    transaction_id: uuid.UUID,
    data: TransactionDatesUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        txn = await set_transaction_dates(db, current_user.id, transaction_id, data)
    except TransactionDateError as error:
        return JSONResponse(status_code=409, content={"code": error.code, "detail": str(error)})
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return (await attach_annotations(db, current_user.id, [txn]))[0]


@router.delete("/transactions/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transaction_endpoint(
    transaction_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    try:
        deleted = await delete_transaction(db, current_user.id, transaction_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/summary", response_model=FinancialSummary)
async def get_summary(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    month: Annotated[int | None, Query(ge=1, le=12)] = None,
    year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
):
    return await get_financial_summary(db, current_user.id, month=month, year=year)


@router.get("/category-summary", response_model=CategorySummaryResponse)
async def get_category_summary_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    month: Annotated[int | None, Query(ge=1, le=12)] = None,
    year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
):
    return await get_category_summary(db, current_user.id, month=month, year=year)


@router.get("/cashflow/settings", response_model=FinanceSettingsResponse)
async def get_cashflow_settings(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await get_or_create_finance_settings(db, current_user.id)


@router.patch("/cashflow/settings", response_model=FinanceSettingsResponse)
async def update_cashflow_settings(
    data: FinanceSettingsUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        return await update_finance_settings(db, current_user.id, data)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.get("/cashflow/items", response_model=list[ScheduledFinanceItemResponse])
async def list_scheduled_finance_items(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await get_scheduled_items(db, current_user.id)


@router.get(
    "/cashflow/conditional-obligations",
    response_model=list[ConditionalRecurringObligationResponse],
)
async def list_conditional_recurring_obligations_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ConditionalRecurringObligationResponse]:
    records = await list_conditional_recurring_obligations(db, current_user.id)
    return [ConditionalRecurringObligationResponse.model_validate(record) for record in records]


@router.post(
    "/cashflow/conditional-obligations",
    response_model=ConditionalRecurringObligationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_conditional_recurring_obligation_endpoint(
    data: ConditionalRecurringObligationCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConditionalRecurringObligationResponse:
    try:
        record = await create_conditional_recurring_obligation(db, current_user.id, data)
        return ConditionalRecurringObligationResponse.model_validate(record)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error


@router.post(
    "/cashflow/conditional-obligations/from-import",
    response_model=ConditionalRecurringObligationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_conditional_recurring_obligation_from_import_endpoint(
    data: ConditionalRecurringObligationFromImportCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=255)],
) -> ConditionalRecurringObligationResponse:
    try:
        record = await create_conditional_recurring_obligation_from_import(
            db, current_user.id, data, idempotency_key=idempotency_key
        )
        await db.commit()
        return ConditionalRecurringObligationResponse.model_validate(record)
    except ConditionalObligationImportError as error:
        await db.rollback()
        raise HTTPException(
            status_code=error.status, detail={"code": error.code, "message": str(error)}
        ) from error
    except ValueError as error:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error


@router.patch(
    "/cashflow/conditional-obligations/{obligation_id}",
    response_model=ConditionalRecurringObligationResponse,
)
async def update_conditional_recurring_obligation_endpoint(
    obligation_id: uuid.UUID,
    data: ConditionalRecurringObligationUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConditionalRecurringObligationResponse:
    try:
        obligation = await update_conditional_recurring_obligation(
            db, current_user.id, obligation_id, data
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    if obligation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conditional obligation not found"
        )
    return ConditionalRecurringObligationResponse.model_validate(obligation)


@router.delete(
    "/cashflow/conditional-obligations/{obligation_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_conditional_recurring_obligation_endpoint(
    obligation_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    if not await delete_conditional_recurring_obligation(db, current_user.id, obligation_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conditional obligation not found"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/cashflow/items",
    response_model=ScheduledFinanceItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_scheduled_finance_item(
    data: ScheduledFinanceItemCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        return await create_scheduled_item(db, current_user.id, data)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.patch("/cashflow/items/{item_id}", response_model=ScheduledFinanceItemResponse)
async def update_scheduled_finance_item(
    item_id: uuid.UUID,
    data: ScheduledFinanceItemUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        item = await update_scheduled_item(db, current_user.id, item_id, data)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Scheduled item not found"
        )
    return item


@router.delete("/cashflow/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scheduled_finance_item(
    item_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    deleted = await delete_scheduled_item(db, current_user.id, item_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Scheduled item not found"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/cashflow/items/{item_id}/confirm", response_model=ScheduledFinanceConfirmationResponse
)
async def confirm_scheduled_finance_item(
    item_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    data: ScheduledFinanceConfirmationRequest | None = None,
) -> ScheduledFinanceConfirmationResponse:
    try:
        transaction = await confirm_scheduled_item(db, current_user.id, item_id, expected=data)
    except ScheduleConfirmationConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    if transaction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Scheduled item not found"
        )
    return ScheduledFinanceConfirmationResponse(
        transaction=TransactionResponse.model_validate(
            (await attach_annotations(db, current_user.id, [transaction]))[0]
        )
    )


@router.get("/scheduled-items/{item_id}/resolutions", response_model=list[ResolutionView])
async def occurrence_resolution_history(
    item_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        return await list_resolutions(db, current_user.id, item_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/scheduled-items/{item_id}/occurrences/{due}/candidates")
async def occurrence_candidates(
    item_id: uuid.UUID, due: date,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ResolutionCandidate]:
    try:
        return await candidates_for_occurrence(db, current_user.id, item_id, due)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.put("/scheduled-items/{item_id}/occurrences/{due}/resolution", status_code=204)
async def put_occurrence_resolution(
    item_id: uuid.UUID, due: date, data: ResolutionInput,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    try:
        await resolve_occurrence(db, current_user.id, item_id, due, data)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=204)


@router.delete("/scheduled-items/{item_id}/occurrences/{due}/resolution", status_code=204)
async def delete_occurrence_resolution(
    item_id: uuid.UUID, due: date,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    if not await clear_resolution(db, current_user.id, item_id, due):
        raise HTTPException(status_code=404, detail="Nie znaleziono decyzji.")
    return Response(status_code=204)


@router.get("/review-queue", response_model=FinanceReviewQueue)
async def review_queue_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> FinanceReviewQueue:
    return await finance_review_queue(db, current_user.id)


@router.get("/cashflow/forecast", response_model=CashflowForecastResponse)
async def get_cashflow_forecast_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await get_cashflow_forecast(db, current_user.id)


@router.get("/cashflow/comparison", response_model=list[CashflowWindow])
async def compare_cashflow_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[CashflowWindow]:
    forecast = await get_cashflow_forecast(db, current_user.id, for_comparison=True)
    return compare_windows(forecast)


@router.get("/cashflow/reference-rate/{currency}")
async def cashflow_reference_rate(
    currency: Literal["EUR", "USD"],
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict[str, str]:
    provider = NbpRateProvider()
    try:
        quote = await provider.get_rate(currency, _local_today(), allow_previous_day=True)
    finally:
        await provider.close()
    if quote is None:
        raise HTTPException(status_code=503, detail="Kurs referencyjny jest niedostępny.")
    return {"currency": currency, "rate": str(quote.rate),
            "effective_date": quote.effective_date.isoformat(), "source": quote.source}


@router.post("/cashflow/scenario", response_model=CashflowScenarioResult)
async def cashflow_scenario(
    data: FinanceScenarioInput,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CashflowScenarioResult:
    try:
        payments = installment_payments(
            start=data.expense_date, amount_minor=data.amount_minor,
            count=data.installments, rate=data.fx_rate, fee_pln_minor=data.fee_pln_minor,
        )
        forecast = await get_cashflow_forecast(db, current_user.id)
        return simulate_payments(forecast, payments=payments)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
