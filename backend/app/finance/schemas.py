import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.finance.account_validation import normalize_bic, normalize_iban
from app.finance.annotation_schemas import AnnotationResponse, AnnotationUpdate
from app.finance.credit_card_schemas import CardConfig, CardSettings
from app.finance.opening_balance_schemas import OpeningBalanceInput, OpeningBalanceView
from app.finance.rule_schemas import AssignmentOrigin


def normalize_color(value: str | None) -> str | None:
    if value is None:
        return None
    return value.upper()


class AccountCreate(BaseModel):
    opening_balance: OpeningBalanceInput = Field(default_factory=OpeningBalanceInput)
    name: str = Field(min_length=1, max_length=200)
    type: str = Field(pattern=r"^(checking|savings|cash|credit|credit_card|investment)$")
    currency: str = Field(default="PLN", min_length=3, max_length=3)
    is_active: bool = True
    is_budget_account: bool = True
    bank_name: str | None = Field(default=None, max_length=200)
    account_holder: str | None = Field(default=None, max_length=200)
    iban: str | None = Field(default=None, max_length=64)
    bic: str | None = Field(default=None, max_length=11)
    notes: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    credit_card: CardConfig | None = None

    _normalize_iban = field_validator("iban")(normalize_iban)
    _normalize_bic = field_validator("bic")(normalize_bic)
    _normalize_color = field_validator("color")(normalize_color)

    @model_validator(mode="after")
    def validate_card_configuration(self) -> "AccountCreate":
        if self.type == "credit_card":
            if self.credit_card is None:
                raise ValueError("Credit card settings are required")
            if self.currency.upper() != "PLN" or not self.is_active:
                raise ValueError("An active PLN account is required for a new card")
            if self.credit_card.expected_version != 0:
                raise ValueError("A new card must use version zero")
        elif self.credit_card is not None:
            raise ValueError("Card settings require the credit_card account type")
        return self


class AccountUpdate(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def forbid_opening_balance_patch(cls, value: object) -> object:
        if isinstance(value, dict) and "opening_balance" in value:
            raise ValueError("Użyj dedykowanej edycji BO.")
        return value

    name: str | None = Field(default=None, min_length=1, max_length=200)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    type: str | None = Field(
        default=None, pattern=r"^(checking|savings|cash|credit|credit_card|investment)$"
    )
    is_active: bool | None = None
    is_budget_account: bool | None = None
    closed_at: dt.date | None = None
    bank_name: str | None = Field(default=None, max_length=200)
    account_holder: str | None = Field(default=None, max_length=200)
    iban: str | None = Field(default=None, max_length=64)
    bic: str | None = Field(default=None, max_length=11)
    notes: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    credit_card: CardConfig | None = None

    @field_validator("credit_card")
    @classmethod
    def reject_null_card(cls, value: CardConfig | None) -> CardConfig:
        if value is None:
            raise ValueError("Card settings cannot be removed; deactivate the account instead")
        return value

    _normalize_iban = field_validator("iban")(normalize_iban)
    _normalize_bic = field_validator("bic")(normalize_bic)
    _normalize_color = field_validator("color")(normalize_color)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str:
        if value is None or value.upper() not in {"PLN", "EUR", "USD"}:
            raise ValueError("Unsupported currency")
        return value.upper()

    @field_validator("name", "type", "is_active", "is_budget_account")
    @classmethod
    def reject_explicit_null(cls, value: str | bool | None) -> str | bool:
        # Omitted PATCH fields retain their defaults and are excluded by
        # exclude_unset; only an explicit null reaches this validator.
        if value is None:
            raise ValueError("Field cannot be null")
        return value


class AccountResponse(BaseModel):
    opening_balance: OpeningBalanceView | None = None
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    type: str
    currency: str
    can_change_currency: bool = False
    is_active: bool
    is_budget_account: bool
    balance_pln: int = 0
    balance_source: int = 0
    bank_name: str | None
    account_holder: str | None
    iban: str | None
    bic: str | None
    notes: str | None
    color: str | None
    opened_at: dt.date
    closed_at: dt.date | None
    created_at: dt.datetime
    updated_at: dt.datetime
    credit_card: CardSettings | None = None

    model_config = {"from_attributes": True}


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    parent_id: uuid.UUID | None = None
    type: str = Field(pattern=r"^(income|expense|transfer)$")
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")

    _normalize_color = field_validator("color")(normalize_color)


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    parent_id: uuid.UUID | None = None
    type: str | None = Field(default=None, pattern=r"^(income|expense|transfer)$")
    is_active: bool | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")

    _normalize_color = field_validator("color")(normalize_color)


class CategoryResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None
    type: str
    is_active: bool
    color: str | None
    created_at: dt.datetime
    updated_at: dt.datetime

    model_config = {"from_attributes": True}


class PostingCreate(BaseModel):
    account_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    source_amount: int = Field(description="Amount in source currency minor units (grosze/centy)")
    source_currency: str = Field(default="PLN", min_length=3, max_length=3)
    base_amount_pln: int = Field(description="Equivalent amount in PLN minor units")
    fx_rate: float = Field(default=1.0, ge=0, allow_inf_nan=False)
    fx_rate_source: str = Field(default="manual", max_length=50)
    direction: str = Field(pattern=r"^(debit|credit)$")
    is_budget_impact: bool = True


class PostingResponse(BaseModel):
    id: uuid.UUID
    transaction_id: uuid.UUID
    account_id: uuid.UUID | None
    category_id: uuid.UUID | None
    source_amount: int
    source_currency: str
    base_amount_pln: int
    fx_rate: float
    fx_rate_source: str
    direction: str
    is_budget_impact: bool
    created_at: dt.datetime
    updated_at: dt.datetime

    model_config = {"from_attributes": True}


class TransactionCreate(BaseModel):
    transaction_date: dt.date | None = None
    purchase_date: dt.date | None = None
    booking_date: dt.date | None = None
    description: str = Field(min_length=1)
    type: str = Field(pattern=r"^(income|expense|transfer|exchange)$")
    is_pending: bool = False
    project_id: uuid.UUID | None = None
    source: str = Field(default="manual", max_length=50)
    postings: list[PostingCreate] = Field(min_length=2)

    @model_validator(mode="after")
    def validate_explicit_dates(self) -> "TransactionCreate":
        if self.purchase_date is not None and self.booking_date is None:
            raise ValueError("Purchase date requires an explicit booking date")
        if self.booking_date is not None:
            if self.transaction_date is not None:
                raise ValueError("Use booking_date or legacy transaction_date, not both")
            if self.type != "expense" or self.source not in {"manual", "document_payment"}:
                raise ValueError("Explicit dates currently require a manual expense")
            if self.source == "document_payment" and self.purchase_date is not None:
                raise ValueError("Document payment cannot infer the purchase date")
        return self


class ManualFxTransactionCreate(BaseModel):
    """Accept a foreign amount and explicit rate, not client-built postings."""

    model_config = {"extra": "forbid"}
    type: Literal["expense", "income"]
    currency: Literal["EUR", "USD"]
    account_id: uuid.UUID
    category_id: uuid.UUID
    amount_minor: int = Field(strict=True, gt=0, le=9007199254740991)
    fx_rate: Decimal = Field(gt=0, lt=1000000, decimal_places=6)
    fx_rate_source: Literal["manual", "nbp"] = "manual"
    description: str = Field(min_length=1)
    transaction_date: dt.date | None = None
    purchase_date: dt.date | None = None
    booking_date: dt.date | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> "ManualFxTransactionCreate":
        if self.type == "expense":
            if self.booking_date is None or self.transaction_date is not None:
                raise ValueError("Podaj datę księgowania wydatku.")
        elif self.transaction_date is None or self.purchase_date or self.booking_date:
            raise ValueError("Podaj datę operacji dla przychodu.")
        return self


class ExpenseRefundCreate(BaseModel):
    """Small manual command: the server owns posting shape, signs and currency."""

    model_config = {"extra": "forbid"}
    account_id: uuid.UUID
    category_id: uuid.UUID
    amount_minor: int = Field(strict=True, gt=0, le=9007199254740991)
    transaction_date: dt.date
    description: str = Field(min_length=1)

    @field_validator("description")
    @classmethod
    def nonblank_description(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Description must not be blank")
        return value


class ExchangeCreate(BaseModel):
    from_account_id: uuid.UUID
    to_account_id: uuid.UUID
    from_amount: int = Field(gt=0, description="Amount in source currency minor units")
    fx_rate: float | None = Field(default=None, gt=0, lt=1000000, allow_inf_nan=False)
    transaction_date: dt.date | None = None
    description: str = Field(min_length=1)


class TransactionUpdate(BaseModel):
    transaction_date: dt.date | None = None
    description: str | None = Field(default=None, min_length=1)
    is_pending: bool | None = None
    project_id: uuid.UUID | None = None


class TransactionEditorLedger(BaseModel):
    """Client-selected creation shape for a ledger replacement.

    The service accepts only shapes that can be identified from persisted
    evidence.  Keeping all existing command schemas in the transport contract
    lets the client use one editor without inventing a second posting format.
    """

    model_config = {"extra": "forbid"}
    kind: Literal["transaction", "manual_fx", "exchange", "refund"]
    data: TransactionCreate | ManualFxTransactionCreate | ExchangeCreate | ExpenseRefundCreate

    @model_validator(mode="after")
    def match_kind_to_command(self) -> "TransactionEditorLedger":
        expected = {
            "transaction": TransactionCreate,
            "manual_fx": ManualFxTransactionCreate,
            "exchange": ExchangeCreate,
            "refund": ExpenseRefundCreate,
        }[self.kind]
        if not isinstance(self.data, expected):
            raise ValueError("Rodzaj edycji nie odpowiada danym polecenia.")  # noqa: TRY004
        return self


class TransactionEditorUpdate(BaseModel):
    model_config = {"extra": "forbid"}
    expected_updated_at: dt.datetime
    expected_date_version: int | None = Field(default=None, ge=0, strict=True)
    ledger: TransactionEditorLedger | None = None
    annotations: AnnotationUpdate | None = None

    @field_validator("expected_updated_at")
    @classmethod
    def require_timezone(cls, value: dt.datetime) -> dt.datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Expected timestamp requires a timezone")
        return value

    @model_validator(mode="after")
    def require_change(self) -> "TransactionEditorUpdate":
        if self.ledger is None and self.annotations is None:
            raise ValueError("Podaj zmianę księgi lub oznaczeń.")
        return self


class TransactionEditorResponse(BaseModel):
    transaction: "TransactionResponse"
    ledger_editable: bool
    ledger_lock_reason: str | None


class TransactionDateMetadataResponse(BaseModel):
    purchase_date: dt.date | None
    booking_date: dt.date | None
    purchase_date_source: Literal["manual", "bank", "document", "import"] | None
    booking_date_source: Literal["manual", "bank", "document", "import"] | None
    version: int
    model_config = {"from_attributes": True}


class TransactionDatesUpdate(BaseModel):
    model_config = {"extra": "forbid"}
    purchase_date: dt.date | None
    booking_date: dt.date
    expected_version: int = Field(ge=0, strict=True)
    expected_updated_at: dt.datetime

    @field_validator("expected_updated_at")
    @classmethod
    def require_timezone(cls, value: dt.datetime) -> dt.datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Expected timestamp requires a timezone")
        return value


class TransactionResponse(BaseModel):
    assignment_origin: AssignmentOrigin | None = None
    annotations: AnnotationResponse | None = None
    effective_description: str = ""
    id: uuid.UUID
    user_id: uuid.UUID
    transaction_date: dt.date = Field(validation_alias="date")
    description: str
    type: str
    is_pending: bool
    project_id: uuid.UUID | None
    created_by: str
    source: str
    postings: list[PostingResponse]
    created_at: dt.datetime
    updated_at: dt.datetime
    date_metadata: TransactionDateMetadataResponse | None = None

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def fallback_description(self) -> "TransactionResponse":
        if not self.effective_description:
            self.effective_description = self.description
        return self


TransactionEditorResponse.model_rebuild()


TransactionDateBasis = Literal["booking", "purchase"]


class TransactionSearch(BaseModel):
    q: str = Field(default="", max_length=200)
    account_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    include_descendants: bool = False
    budget_accounts_only: bool = False
    date_basis: TransactionDateBasis = "booking"
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    currency: Literal["PLN", "EUR", "USD"] | None = None
    type: Literal["income", "expense", "transfer", "exchange"] | None = None
    min_amount_pln: int | None = Field(default=None, ge=0, le=9007199254740991)
    max_amount_pln: int | None = Field(default=None, ge=0, le=9007199254740991)
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10000000)

    @model_validator(mode="after")
    def validate_ranges(self) -> "TransactionSearch":
        self.q = self.q.strip()
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("Data od nie może być późniejsza niż data do")
        if (
            self.min_amount_pln is not None
            and self.max_amount_pln is not None
            and self.min_amount_pln > self.max_amount_pln
        ):
            raise ValueError("Kwota od nie może być większa niż kwota do")
        return self


class TransactionHistoryItem(TransactionResponse):
    ledger_editable: bool | None = None
    ledger_lock_reason: str | None = None
    import_batch_id: uuid.UUID | None = None
    import_row_id: uuid.UUID | None = None
    import_posting_id: uuid.UUID | None = None
    import_evidence_id: uuid.UUID | None = None
    financial_document_ids: list[uuid.UUID] = Field(default_factory=list)


class TransactionSearchItem(TransactionHistoryItem):
    matched_category_amount_pln: int | None = None


class BalanceReconciliationInput(BaseModel):
    day: dt.date
    statement_minor: str = Field(pattern=r"^-?[0-9]{1,19}$")


class BalanceReconciliationResponse(BaseModel):
    day: dt.date
    currency: str
    ledger_minor: str
    statement_minor: str
    difference_minor: str


class TransactionSearchResponse(BaseModel):
    items: list[TransactionSearchItem]
    total: int
    limit: int
    offset: int


class ScheduledFinanceConfirmationRequest(BaseModel):
    due_date: dt.date
    expected_amount_pln: int = Field(gt=0, strict=True)


class ScheduledFinanceConfirmationResponse(BaseModel):
    transaction: TransactionResponse


class FinancialSummary(BaseModel):
    accounts: list[dict]
    balance_all_pln: int = 0
    balance_budget_pln: int = 0
    income_total_pln: int
    expense_total_pln: int
    net_total_pln: int
    month: int
    year: int


class CategorySpendResponse(BaseModel):
    category_id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None
    total_pln: int


class CategorySummaryResponse(BaseModel):
    month: int
    year: int
    groups: list[CategorySpendResponse]
    categories: list[CategorySpendResponse]
    tree: list["CategoryTreeNode"] = Field(default_factory=list)


class CategoryTreeNode(BaseModel):
    category_id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None
    is_active: bool
    direct_total_pln: int
    total_pln: int
    children: list["CategoryTreeNode"] = Field(default_factory=list)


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


class CashflowForecastResponse(BaseModel):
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
