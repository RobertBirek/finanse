import datetime as dt
import uuid

from pydantic import BaseModel, Field


class CategoryBudgetCreate(BaseModel):
    category_id: uuid.UUID
    amount_pln: int = Field(gt=0)
    effective_month: dt.date | None = None


class CategoryBudgetUpdate(BaseModel):
    amount_pln: int = Field(gt=0)
    effective_month: dt.date | None = None


class CategoryBudgetResponse(BaseModel):
    id: uuid.UUID
    category_id: uuid.UUID
    amount_pln: int

    model_config = {"from_attributes": True}


class BudgetStatusItem(BaseModel):
    category_id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None
    budget_amount_pln: int
    spent_pln: int
    remaining_pln: int


class BudgetStatusResponse(BaseModel):
    history_available: bool = True
    month: int
    year: int
    items: list[BudgetStatusItem]
    total_budget_pln: int = 0
    total_spent_pln: int = 0
    remaining_pln: int = 0
