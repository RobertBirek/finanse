import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class FinanceSettingsUpdate(BaseModel):
    payday_day: int | None = Field(default=None, ge=1, le=28)
    payday_account_id: uuid.UUID | None = None
    forecast_horizon_days: int | None = Field(default=None, ge=1, le=90)
    overdue_grace_days: int | None = Field(default=None, ge=0, le=14)


class FinanceSettingsResponse(BaseModel):
    payday_day: int
    payday_account_id: uuid.UUID | None
    forecast_horizon_days: int
    overdue_grace_days: int

    model_config = {"from_attributes": True}


class ScheduledFinanceItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: Literal["income", "expense"]
    account_id: uuid.UUID
    category_id: uuid.UUID
    currency: str = Field(min_length=3, max_length=3)
    cadence: Literal["monthly", "annual"] = "monthly"
    due_month: int | None = Field(default=None, ge=1, le=12)
    due_day: int = Field(ge=1, le=28)
    amount_method: Literal["fixed", "last_actual"]
    fixed_amount_pln: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_amount_method(self) -> "ScheduledFinanceItemCreate":
        if self.cadence == "annual" and self.due_month is None:
            raise ValueError("due_month is required for annual cadence")
        if self.cadence == "monthly" and self.due_month is not None:
            raise ValueError("due_month must be omitted for monthly cadence")
        if self.cadence == "annual" and self.currency.upper() != "PLN":
            raise ValueError("annual scheduled items support PLN only")
        if self.amount_method == "fixed" and self.fixed_amount_pln is None:
            raise ValueError("fixed_amount_pln is required for fixed amount_method")
        if self.amount_method == "last_actual" and self.fixed_amount_pln is not None:
            raise ValueError("fixed_amount_pln must be omitted for last_actual amount_method")
        self.currency = self.currency.upper()
        return self


class ScheduledFinanceItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    account_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    cadence: Literal["monthly", "annual"] | None = None
    due_month: int | None = Field(default=None, ge=1, le=12)
    due_day: int | None = Field(default=None, ge=1, le=28)
    amount_method: Literal["fixed", "last_actual"] | None = None
    fixed_amount_pln: int | None = Field(default=None, gt=0)
    is_active: bool | None = None


class ScheduledFinanceItemResponse(BaseModel):
    id: uuid.UUID
    name: str
    type: Literal["income", "expense"]
    account_id: uuid.UUID
    category_id: uuid.UUID
    currency: str
    cadence: Literal["monthly", "annual"]
    due_month: int | None
    due_day: int
    amount_method: Literal["fixed", "last_actual"]
    fixed_amount_pln: int | None
    is_active: bool

    model_config = {"from_attributes": True}


class ConditionalRecurringObligationCreate(BaseModel):
    """A recurring expense whose payment path is selected by an explicit condition.

    Amounts remain in their native currency.  This declaration never creates a
    transaction and cannot be converted into a PLN forecast implicitly.
    """

    model_config = {"extra": "forbid"}

    name: str = Field(min_length=1, max_length=200)
    condition_key: str = Field(min_length=1, max_length=100)
    condition_state: Literal["unknown", "satisfied", "not_satisfied"] = "unknown"
    cadence: Literal["monthly", "annual"] = "monthly"
    due_month: int | None = Field(default=None, ge=1, le=12)
    due_day: int = Field(ge=1, le=28)
    primary_account_id: uuid.UUID
    primary_amount_minor: int = Field(gt=0, le=9007199254740991)
    primary_currency: Literal["PLN", "EUR", "USD"]
    fallback_account_id: uuid.UUID
    fallback_amount_minor: int | None = Field(default=None, gt=0, le=9007199254740991)
    fallback_currency: Literal["PLN", "EUR", "USD"]

    @field_validator("name", "condition_key")
    @classmethod
    def require_nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Field must not be blank")
        return value

    @model_validator(mode="after")
    def validate_recurrence(self) -> "ConditionalRecurringObligationCreate":
        if self.cadence == "annual" and self.due_month is None:
            raise ValueError("due_month is required for annual cadence")
        if self.cadence == "monthly" and self.due_month is not None:
            raise ValueError("due_month must be omitted for monthly cadence")
        return self


class ConditionalRecurringObligationFromImportCreate(ConditionalRecurringObligationCreate):
    """Explicit, evidence-bound declaration created only through the import command."""

    import_evidence_id: uuid.UUID
    existing_obligation_ids: list[uuid.UUID] = Field(default_factory=list)
    existing_obligation_snapshot: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ConditionalRecurringObligationUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    name: str | None = Field(default=None, min_length=1, max_length=200)
    condition_key: str | None = Field(default=None, min_length=1, max_length=100)
    condition_state: Literal["unknown", "satisfied", "not_satisfied"] | None = None
    cadence: Literal["monthly", "annual"] | None = None
    due_month: int | None = Field(default=None, ge=1, le=12)
    due_day: int | None = Field(default=None, ge=1, le=28)
    primary_account_id: uuid.UUID | None = None
    primary_amount_minor: int | None = Field(default=None, gt=0, le=9007199254740991)
    primary_currency: Literal["PLN", "EUR", "USD"] | None = None
    fallback_account_id: uuid.UUID | None = None
    fallback_amount_minor: int | None = Field(default=None, gt=0, le=9007199254740991)
    fallback_currency: Literal["PLN", "EUR", "USD"] | None = None
    is_active: bool | None = None

    @field_validator("name", "condition_key")
    @classmethod
    def require_nonblank(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("Field must not be blank")
        return value

    @model_validator(mode="after")
    def reject_null_required_fields(self) -> "ConditionalRecurringObligationUpdate":
        nullable = {"due_month", "fallback_amount_minor"}
        for name in self.model_fields_set - nullable:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class ConditionalRecurringObligationResponse(BaseModel):
    id: uuid.UUID
    name: str
    condition_key: str
    condition_state: Literal["unknown", "satisfied", "not_satisfied"]
    cadence: Literal["monthly", "annual"]
    due_month: int | None
    due_day: int
    primary_account_id: uuid.UUID
    primary_amount_minor: int
    primary_currency: Literal["PLN", "EUR", "USD"]
    fallback_account_id: uuid.UUID
    fallback_amount_minor: int | None
    fallback_currency: Literal["PLN", "EUR", "USD"]
    is_active: bool

    model_config = {"from_attributes": True}


class CashflowDay(BaseModel):
    date: dt.date
    projected_balance_pln: int


class CashflowSuggestion(BaseModel):
    source: Literal["recurring", "financial_document", "conditional_recurring_obligation"] = (
        "recurring"
    )
    source_key: str | None = None
    scheduled_item_id: uuid.UUID | None = None
    financial_document_id: uuid.UUID | None = None
    conditional_recurring_obligation_id: uuid.UUID | None = None
    name: str
    type: Literal["income", "expense"]
    due_date: dt.date | None
    amount_minor: int | None = None
    currency: str = "PLN"
    amount_pln: int | None
    status: Literal[
        "due",
        "overdue",
        "overdue_uncertain",
        "matched_actual",
        "amount_unknown",
        "match_uncertain",
        "condition_unresolved",
        "native_currency_forecast_unsupported",
        "fallback_amount_unknown",
    ]
    included_in_forecast: bool
    actual_transaction_id: uuid.UUID | None = None
    resolution: Literal["linked", "not_performed"] | None = None
    exclusion_reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_source_identity(self) -> "CashflowSuggestion":
        if not self.source_key:
            raise ValueError("source_key is required")
        if self.source == "recurring":
            if (
                self.scheduled_item_id is None
                or self.financial_document_id is not None
                or self.conditional_recurring_obligation_id is not None
            ):
                raise ValueError("recurring source requires only scheduled_item_id")
        elif self.source == "financial_document":
            if (
                self.financial_document_id is None
                or self.scheduled_item_id is not None
                or self.conditional_recurring_obligation_id is not None
            ):
                raise ValueError("financial_document source requires only financial_document_id")
        elif (
            self.conditional_recurring_obligation_id is None
            or self.scheduled_item_id is not None
            or self.financial_document_id is not None
        ):
            raise ValueError("conditional source requires only conditional_recurring_obligation_id")
        return self


class CashflowBudgetSummary(BaseModel):
    total_budget_pln: int
    total_spent_pln: int
    remaining_pln: int


class ForecastInstallment(BaseModel):
    loan_id: uuid.UUID
    loan_name: str
    installment_id: uuid.UUID
    due_date: dt.date
    remaining_pln: int = Field(gt=0)
    status: Literal["included", "possible_duplicate", "account_unavailable"]
    possible_sources: list[str] = Field(default_factory=list)


class CashflowShortfall(BaseModel):
    date: dt.date
    missing_pln: int = Field(gt=0)
    at_opening: bool


class CashflowWindow(BaseModel):
    days: int
    end_date: dt.date
    closing_balance_pln: int
    lowest_balance_pln: int
    first_shortfall: CashflowShortfall | None
    has_exclusions: bool


class CashflowForecastResponse(BaseModel):
    available_today_pln: int | None = None
    first_shortfall: CashflowShortfall | None = None
    loan_installments: list[ForecastInstallment] = Field(default_factory=list)
    last_payday: dt.date
    next_payday: dt.date
    opening_balance_pln: int
    projected_balance_before_next_payday_pln: int | None
    safe_daily_limit_pln: int | None
    lowest_balance_pln: int
    lowest_balance_before_payday: CashflowDay
    days: list[CashflowDay]
    suggestions: list[CashflowSuggestion]
    budgets: CashflowBudgetSummary
    has_excluded_obligations: bool = False
    has_excluded_obligations_before_payday: bool = False
    excluded_obligation_reasons: list[str] = Field(default_factory=list)
