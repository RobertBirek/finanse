"""Public import representations contain source evidence, never client ledger postings."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.finance.imports.card_statements import CardHeaderDecision
from app.finance.imports.contracts import (
    Bank,
    Check,
    ImportKind,
    MinorUnits,
    NonnegativeMinorUnits,
    ScheduleRow,
    SourcePosition,
    StatementRow,
)
from app.finance.loan_schedule_schemas import ScheduleSourceActivation


class ImportDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class AutoPostSettings(ImportDTO):
    enabled: StrictBool = False
    expense_category_id: uuid.UUID | None = None
    income_category_id: uuid.UUID | None = None


class AutoPostRequest(ImportDTO):
    revision_id: uuid.UUID
    account_id: uuid.UUID | None = None


class AutoPostSummary(ImportDTO):
    id: uuid.UUID
    state: Literal["queued", "done"]
    reason: str | None
    posted_count: int
    review_count: int
    manual: bool = False


class VeloCardCharge(ImportDTO):
    row_key: str
    kind: Literal["principal", "plan_interest", "cash_interest"]
    booking_date: dt.date
    amount_pln: NonnegativeMinorUnits


class VeloCardInstallment(ImportDTO):
    principal_pln: NonnegativeMinorUnits
    interest_pln: NonnegativeMinorUnits
    total_pln: NonnegativeMinorUnits
    included_in_minimum: bool


class VeloCardBreakdown(ImportDTO):
    due_date: dt.date | None
    cycle_debt_pln: MinorUnits | None
    minimum_pln: NonnegativeMinorUnits | None
    installment_original_principal_pln: NonnegativeMinorUnits | None = None
    future_installment_principal_pln: NonnegativeMinorUnits | None
    komfort_installment: VeloCardInstallment | None
    unassigned_installment_charges: list[VeloCardCharge]
    cash_interest_charges: list[VeloCardCharge]


class CardStatementPlanObservation(ImportDTO):
    batch_id: uuid.UUID
    source_id: uuid.UUID
    period_end: dt.date
    breakdown: VeloCardBreakdown


class SourceDTO(ImportDTO):
    id: uuid.UUID
    batch_id: uuid.UUID
    document_id: uuid.UUID
    sha256: str
    original_name: str
    bank: Bank | None = None
    layout: str | None = None
    parser_version: str | None = None
    processing_state: Literal["queued", "processing", "ready", "error", "unsupported"]
    validation_state: Literal["passed", "needs_review", "blocked"]
    current_revision_id: uuid.UUID | None = None
    candidate_revision_id: uuid.UUID | None = None
    candidate_parser_version: str | None = None
    candidate_checks: list[Check] = Field(default_factory=list)
    schedule_activations: list[ScheduleSourceActivation] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    auto_post: AutoPostSummary | None = None
    velo_card_breakdown: VeloCardBreakdown | None = None
    has_account_reference: bool = False


class ReviewGroupDTO(ImportDTO):
    id: uuid.UUID
    version: int
    state: Literal["draft", "ready", "committed", "deferred"]
    row_ids: list[uuid.UUID]
    decision: dict[str, object] | None


class BatchDTO(ImportDTO):
    id: uuid.UUID
    kind: ImportKind
    version: int
    archived_at: dt.datetime | None
    commit_state: Literal["not_committed", "partial", "committed"]
    sources: list[SourceDTO] = Field(default_factory=list)
    unresolved_count: int = 0
    groups: list[ReviewGroupDTO] = Field(default_factory=list)


class ImportHistoryItem(ImportDTO):
    id: uuid.UUID
    created_at: dt.datetime
    archived_at: dt.datetime | None
    commit_state: Literal["not_committed", "partial", "committed"]
    source_names: list[str]
    unresolved_count: int


class ImportHistoryPage(ImportDTO):
    items: list[ImportHistoryItem]
    total: int
    offset: int
    limit: int


class RowDTO(ImportDTO):
    id: uuid.UUID
    source_id: uuid.UUID
    revision_id: uuid.UUID
    source_key: str
    position: SourcePosition
    kind: ImportKind
    bank_fields: StatementRow | None = None
    schedule_fields: ScheduleRow | None = None
    candidate_ids: list[uuid.UUID] = Field(default_factory=list)
    decision: dict[str, object] | None = None
    auto_post_reason: str | None = None
    can_remember_recipient: bool = False
    recipient_category_id: uuid.UUID | None = None


class RowPage(ImportDTO):
    items: list[RowDTO]
    total: int
    offset: int
    limit: int


class SourceUploadResult(ImportDTO):
    source: SourceDTO
    is_duplicate: bool
    existing_batch_id: uuid.UUID | None = None


Version = Annotated[int, Field(strict=True, ge=1)]
ImportAction = Literal["create", "link", "defer"]
TransactionKind = Literal["expense", "income", "expense_refund", "transfer", "exchange"]


class ImportDecisionInput(ImportDTO):
    group_id: uuid.UUID
    row_ids: list[uuid.UUID] = Field(min_length=1)
    remember_recipient: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    action: ImportAction
    kind: TransactionKind | None = None
    account_id: uuid.UUID | None = None
    other_account_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    existing_transaction_id: uuid.UUID | None = None
    fee_category_id: uuid.UUID | None = None
    manual_rate: Decimal | None = Field(default=None, gt=0, lt=1000000, decimal_places=6)
    acknowledgements: list[str] = Field(default_factory=list)
    card_header: CardHeaderDecision | None = None

    @model_validator(mode="after")
    def validate_intent(self) -> Self:
        if len(set(self.row_ids)) != len(self.row_ids):
            raise ValueError("A row cannot occur twice in one group")
        if self.action == "defer":
            if self.existing_transaction_id is not None:
                raise ValueError("A deferred row cannot also claim an existing payment")
            return self
        if self.kind is None or self.account_id is None:
            raise ValueError("A financial decision requires its type and existing account")
        if self.action == "link":
            if self.existing_transaction_id is None:
                raise ValueError("A link requires the explicitly selected existing transaction")
        else:
            if self.existing_transaction_id is not None:
                raise ValueError("A new transaction cannot also be an existing transaction")
            if self.kind in {"expense", "income", "expense_refund"} and self.category_id is None:
                raise ValueError("A new external payment requires a category")
            if self.kind in {"transfer", "exchange"} and (
                self.other_account_id is None or self.other_account_id == self.account_id
            ):
                raise ValueError("A transfer requires two distinct existing accounts")
        return self


class DecisionUpdate(ImportDTO):
    expected_version: Version
    decisions: list[ImportDecisionInput] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_groups_and_rows(self) -> Self:
        if len({decision.group_id for decision in self.decisions}) != len(self.decisions):
            raise ValueError("Each group has exactly one decision per update")
        rows = [row for decision in self.decisions for row in decision.row_ids]
        if len(set(rows)) != len(rows):
            raise ValueError("The same source row cannot belong to two selected groups")
        return self


class PreviewRequest(ImportDTO):
    expected_version: Version
    group_ids: list[uuid.UUID] = Field(min_length=1)
    acknowledgements: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_distinct_groups(self) -> Self:
        if len(set(self.group_ids)) != len(self.group_ids):
            raise ValueError("Preview requires distinct complete groups")
        return self


class CommitRequest(ImportDTO):
    preview_id: uuid.UUID
    request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class CommitResult(ImportDTO):
    receipt_id: uuid.UUID
    batch_id: uuid.UUID
    request_hash: str
    transaction_ids: list[uuid.UUID]
    linked_row_ids: list[uuid.UUID]
    remaining_group_ids: list[uuid.UUID]
    commit_state: Literal["not_committed", "partial", "committed"]


class JobDTO(ImportDTO):
    id: uuid.UUID
    source_id: uuid.UUID
    revision_id: uuid.UUID
    state: Literal["queued", "processing", "ready", "error", "unsupported"]
    attempt: int
    error_code: str | None = None


class ExistingCandidate(ImportDTO):
    transaction_id: uuid.UUID
    account_posting_id: uuid.UUID
    strength: Literal["strong", "possible"]
    reasons: list[str]
    conflicts: list[str]


class PreviewDTO(ImportDTO):
    id: uuid.UUID
    batch_id: uuid.UUID
    version: int
    request_hash: str
    new_transaction_count: int
    linked_transaction_count: int
    warnings: list[str]
    payload: dict[str, object]
