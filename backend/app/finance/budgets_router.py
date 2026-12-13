import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.finance.monthly_comparison import MonthlyComparison, monthly_comparison
from app.finance.schemas import (
    BudgetStatusResponse,
    CategoryBudgetCreate,
    CategoryBudgetResponse,
    CategoryBudgetUpdate,
)
from app.finance.service import (
    create_budget,
    delete_budget,
    get_budget_status,
    get_budgets,
    update_budget,
)
from app.identity.models import User
from app.identity.router import get_current_user

router = APIRouter()


@router.get("/budgets", response_model=list[CategoryBudgetResponse])
async def list_budgets(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    effective_month: date | None = None,
):
    try:
        return await get_budgets(db, current_user.id, effective_month)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/budgets", response_model=CategoryBudgetResponse, status_code=status.HTTP_201_CREATED)
async def create_budget_endpoint(
    data: CategoryBudgetCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        return await create_budget(db, current_user.id, data)
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Budget for this category already exists",
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.patch("/budgets/{budget_id}", response_model=CategoryBudgetResponse)
async def update_budget_endpoint(
    budget_id: uuid.UUID,
    data: CategoryBudgetUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        budget = await update_budget(db, current_user.id, budget_id, data)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if budget is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")
    return budget


@router.delete("/budgets/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_budget_endpoint(
    budget_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    effective_month: date | None = None,
) -> Response:
    try:
        deleted = await delete_budget(db, current_user.id, budget_id, effective_month)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/budget-status", response_model=BudgetStatusResponse)
async def get_budget_status_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    month: Annotated[int | None, Query(ge=1, le=12)] = None,
    year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
):
    return await get_budget_status(db, current_user.id, month=month, year=year)


@router.get("/reports/monthly-comparison", response_model=MonthlyComparison)
async def monthly_comparison_endpoint(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    month: Annotated[int, Query(ge=1, le=12)],
    year: Annotated[int, Query(ge=2000, le=2100)],
) -> MonthlyComparison:
    return await monthly_comparison(db, current_user.id, month, year)
