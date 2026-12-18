import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.finance import loan_documents, loans, payoff_progress
from app.finance.cashflow import get_cashflow_forecast, get_planning_forecast
from app.finance.dates import _local_today
from app.finance.imports.queries import card_statement_plans
from app.finance.imports.schemas import CardStatementPlanObservation
from app.finance.loan_comparison import DocumentTerms, compare_documents
from app.finance.loan_reconciliation import StalePaymentMatch
from app.finance.loan_schedule_projection import ScheduleMutationConflict
from app.finance.loan_schedule_router import history_routes as schedule_history_routes
from app.finance.loan_schemas import (
    LoanCreate,
    LoanDetailResponse,
    LoanInstallmentCreate,
    LoanInstallmentResponse,
    LoanInstallmentUpdate,
    LoanPaymentCandidatesResponse,
    LoanPaymentCreate,
    LoanResponse,
    LoanUpdate,
)
from app.finance.loan_terms import Terms, agreement_terms, schedule_terms
from app.finance.monthly_payoff import MonthlyPlan, MonthlyRequest
from app.finance.overpayment import Assumptions, Comparison, compare
from app.finance.overpayment_liquidity import (
    LiquidityComparison,
    LiquidityRequest,
    assess_liquidity,
)
from app.finance.payoff_preparation import Preparation, prepare
from app.finance.repayment_strategy import Portfolio, Strategies, compare_strategies
from app.finance.strategy_liquidity import FundedStrategies, FundingRequest, funding_check
from app.identity.models import User
from app.identity.router import get_current_user

router = APIRouter(prefix="/loans")
router.include_router(schedule_history_routes)


@router.get("/card-statement-plans", response_model=list[CardStatementPlanObservation])
async def list_card_statement_plans(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[CardStatementPlanObservation]:
    return await card_statement_plans(db, current_user.id)


def _error(error: Exception) -> HTTPException:
    if isinstance(error, (ScheduleMutationConflict, StalePaymentMatch)):
        return HTTPException(409, str(error))
    if isinstance(error, IntegrityError):
        return HTTPException(409, "Loan record conflicts with an existing record")
    if isinstance(error, LookupError):
        return HTTPException(404, str(error))
    return HTTPException(
        409
        if "linked" in str(error).lower()
        or "already" in str(error).lower()
        or "exceeds" in str(error).lower()
        else 422,
        str(error),
    )


@router.get("", response_model=list[LoanResponse])
async def list_loans(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[LoanResponse]:
    return await loans.get_loans(db, current_user.id)


@router.post("", response_model=LoanDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_loan(
    data: LoanCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoanDetailResponse:
    try:
        loan = await loans.create_loan(db, current_user.id, data)
        return await loans.get_loan(db, current_user.id, loan.id)  # type: ignore[return-value]
    except (ValueError, LookupError, IntegrityError) as error:
        raise _error(error)


@router.get("/{loan_id}", response_model=LoanDetailResponse)
async def get_loan(
    response: Response,
    loan_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoanDetailResponse:
    response.headers["Cache-Control"] = "no-store"
    loan = await loans.get_loan(db, current_user.id, loan_id)
    if loan is None:
        raise HTTPException(404, "Loan not found")
    return loan


@router.patch("/{loan_id}", response_model=LoanDetailResponse)
async def update_loan(
    loan_id: uuid.UUID,
    data: LoanUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoanDetailResponse:
    try:
        loan = await loans.update_loan(db, current_user.id, loan_id, data)
    except ValueError as error:
        raise _error(error)
    if loan is None:
        raise HTTPException(404, "Loan not found")
    return await loans.get_loan(db, current_user.id, loan.id)  # type: ignore[return-value]


@router.post(
    "/{loan_id}/installments",
    response_model=LoanInstallmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_installment(
    loan_id: uuid.UUID,
    data: LoanInstallmentCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoanInstallmentResponse:
    try:
        installment = await loans.create_loan_installment(db, current_user.id, loan_id, data)
    except (ValueError, LookupError, IntegrityError) as error:
        raise _error(error)
    detail = await loans.get_loan(db, current_user.id, loan_id)
    return next(row for row in detail.installments if row.id == installment.id)  # type: ignore[union-attr]


@router.patch("/{loan_id}/installments/{installment_id}", response_model=LoanInstallmentResponse)
async def update_installment(
    loan_id: uuid.UUID,
    installment_id: uuid.UUID,
    data: LoanInstallmentUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoanInstallmentResponse:
    try:
        installment = await loans.update_loan_installment(
            db, current_user.id, loan_id, installment_id, data
        )
    except (ValueError, IntegrityError) as error:
        raise _error(error)
    if installment is None:
        raise HTTPException(404, "Installment not found")
    detail = await loans.get_loan(db, current_user.id, loan_id)
    return next(row for row in detail.installments if row.id == installment.id)  # type: ignore[union-attr]


@router.delete("/{loan_id}/installments/{installment_id}", status_code=204)
async def delete_installment(
    loan_id: uuid.UUID,
    installment_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    try:
        deleted = await loans.delete_loan_installment(db, current_user.id, loan_id, installment_id)
    except ValueError as error:
        raise _error(error)
    if not deleted:
        raise HTTPException(404, "Installment not found")
    return Response(status_code=204)


@router.post("/{loan_id}/installments/{installment_id}/payments", response_model=LoanDetailResponse)
async def link_payment(
    loan_id: uuid.UUID,
    installment_id: uuid.UUID,
    data: LoanPaymentCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoanDetailResponse:
    try:
        detail = await loans.link_loan_payment(
            db,
            current_user.id,
            loan_id,
            installment_id,
            data.transaction_id,
            match_token=data.match_token,
            additional_transaction_ids=tuple(data.additional_transaction_ids),
        )
    except (ValueError, LookupError, IntegrityError) as error:
        raise _error(error)
    if detail is None:
        raise HTTPException(404, "Loan or installment not found")
    return detail


@router.get(
    "/{loan_id}/installments/{installment_id}/payment-candidates",
    response_model=LoanPaymentCandidatesResponse,
)
async def candidates(
    loan_id: uuid.UUID,
    installment_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LoanPaymentCandidatesResponse:
    try:
        result = await loans.get_loan_payment_candidates(
            db, current_user.id, loan_id, installment_id, limit, offset
        )
    except ValueError as error:
        raise _error(error)
    if result is None:
        raise HTTPException(404, "Loan or installment not found")
    return result


@router.delete("/{loan_id}/payments/{link_id}", status_code=204)
async def unlink_payment(
    loan_id: uuid.UUID,
    link_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    if not await loans.unlink_loan_payment(db, current_user.id, loan_id, link_id):
        raise HTTPException(404, "Payment link not found")
    return Response(status_code=204)


@router.post("/overpayment/preview", dependencies=[Depends(get_current_user)])
def preview_overpayment(data: Assumptions, response: Response) -> Comparison:
    return _comparison(data, response)


def _comparison(data: Assumptions, response: Response) -> Comparison:
    response.headers["Cache-Control"] = "no-store"
    try:
        return compare(data)
    except ValueError as error:
        raise HTTPException(422, "Sprawdź kwoty, okres i oprocentowanie.") from error


@router.post("/overpayment/liquidity")
async def preview_overpayment_liquidity(
    data: LiquidityRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LiquidityComparison:
    comparison = _comparison(data, response)
    today = _local_today()
    forecast = await get_cashflow_forecast(db, current_user.id, today=today)
    return LiquidityComparison(
        **comparison.model_dump(), liquidity=assess_liquidity(data, forecast, today)
    )


@router.post("/strategies/preview", dependencies=[Depends(get_current_user)])
def preview_strategies(data: Portfolio, response: Response) -> Strategies:
    return _strategies(data, response)


def _strategies(data: Portfolio, response: Response) -> Strategies:
    response.headers["Cache-Control"] = "no-store"
    try:
        return compare_strategies(data)
    except ValueError as error:
        raise HTTPException(422, "Sprawdź zakres dat, kwoty i oprocentowanie.") from error


@router.get("/{loan_id}/schedule/{revision_id}/terms")
async def read_schedule_terms(
    loan_id: uuid.UUID,
    revision_id: uuid.UUID,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Terms:
    response.headers["Cache-Control"] = "no-store"
    return await schedule_terms(db, current_user.id, loan_id, revision_id)


@router.get("/strategies/prepare")
async def prepare_monthly_plan(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Preparation:
    response.headers["Cache-Control"] = "no-store"
    today = _local_today()
    details = await loans.planning_details(db, current_user.id, today)
    forecast = await get_planning_forecast(db, current_user.id, today=today)
    return prepare(current_user.id, details, forecast, today)


@router.post("/strategies/monthly")
async def preview_monthly_plan(
    data: MonthlyRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> MonthlyPlan:
    response.headers["Cache-Control"] = "no-store"
    today = _local_today()
    forecast = await get_planning_forecast(db, current_user.id, today=today)
    try:
        result, _ = await payoff_progress.preview(db, current_user.id, data, today, forecast)
        return result
    except payoff_progress.PlanConflict as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, "Sprawdź zakres dat, kwoty i oprocentowanie.") from error


@router.get("/strategies/tracking")
async def read_progress(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[payoff_progress.Progress]:
    response.headers["Cache-Control"] = "no-store"
    return await payoff_progress.history(db, current_user.id, _local_today())


@router.post("/strategies/tracking")
async def save_progress(
    data: payoff_progress.SaveRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> uuid.UUID:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await payoff_progress.save(db, current_user.id, data, _local_today())
    except payoff_progress.PlanConflict as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, "Sprawdź dane planu.") from error


@router.put("/strategies/tracking/{plan_id}/targets/{target_id}", status_code=204)
async def confirm_progress(
    plan_id: uuid.UUID,
    target_id: uuid.UUID,
    data: payoff_progress.Confirmation,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    try:
        await payoff_progress.change(db, current_user.id, plan_id, data, _local_today(), target_id)
    except payoff_progress.PlanConflict as error:
        raise HTTPException(409, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, "Nie znaleziono celu.") from error


@router.post("/strategies/tracking/{plan_id}/archive", status_code=204)
async def archive_progress(
    plan_id: uuid.UUID,
    data: payoff_progress.PlanVersion,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    try:
        await payoff_progress.change(db, current_user.id, plan_id, data, _local_today())
    except payoff_progress.PlanConflict as error:
        raise HTTPException(409, str(error)) from error
    except LookupError as error:
        raise HTTPException(404, "Nie znaleziono planu.") from error


@router.post("/strategies/liquidity")
async def preview_strategy_liquidity(
    data: FundingRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> FundedStrategies:
    plans = _strategies(data, response)
    forecast = await get_cashflow_forecast(db, current_user.id, today=_local_today())
    try:
        funding = funding_check(plans, forecast, data.reserve)
    except ValueError as error:
        raise HTTPException(422, "Kwoty przekraczają obsługiwany zakres.") from error
    return FundedStrategies(**plans.model_dump(), funding=funding)


@router.get("/{loan_id}/document-comparison")
async def read_comparison(
    loan_id: uuid.UUID,
    first: uuid.UUID,
    second: uuid.UUID,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[DocumentTerms]:
    response.headers["Cache-Control"] = "no-store"
    return await compare_documents(db, current_user.id, loan_id, first, second)


@router.get("/documents/{document_id}/terms")
async def read_agreement_terms(
    document_id: uuid.UUID,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Terms:
    response.headers["Cache-Control"] = "no-store"
    return await agreement_terms(db, current_user.id, document_id)


@router.get("/documents/links")
async def loan_links(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[loan_documents.LinkedDocument]:
    response.headers["Cache-Control"] = "no-store"
    return await loan_documents.linked(db, current_user.id)


@router.get("/documents/{document_id}/match")
async def match_document(
    document_id: uuid.UUID,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> loan_documents.Proposal:
    response.headers["Cache-Control"] = "no-store"
    try:
        return await loan_documents.review(db, current_user.id, document_id)
    except (LookupError, ValueError) as error:
        raise _error(error) from error


@router.put("/documents/{document_id}/link", status_code=204)
async def confirm_document(
    document_id: uuid.UUID,
    data: loan_documents.Confirmation,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    try:
        await loan_documents.review(db, current_user.id, document_id, data)
    except (LookupError, ValueError, IntegrityError) as error:
        raise _error(error) from error


@router.delete("/documents/links/{link_id}", status_code=204)
async def remove_link(
    link_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    try:
        await loan_documents.unlink(db, current_user.id, link_id)
    except LookupError as error:
        raise _error(error) from error
