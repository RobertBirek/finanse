import uuid
from datetime import date

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.finance import allegro_pay_models as _allegro_pay_models  # noqa: F401
from app.finance import credit_card_models as _credit_card_models
from app.finance import loan_schedule_models as _loan_schedule_models  # noqa: F401
from app.finance import opening_balance_models as _opening_balance_models  # noqa: F401
from app.finance import receipt_models as _receipt_models  # noqa: F401
from app.finance import receipt_read_models as _receipt_read_models  # noqa: F401
from app.finance.annotation_models import TransactionAnnotation, TransactionTag
from app.finance.imports import models as _bank_import_models  # noqa: F401


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_account_id_owner"),
        CheckConstraint(
            "color IS NULL OR color ~ '^#[0-9A-F]{6}$'",
            name="ck_accounts_color_hex",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PLN")
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_budget_account: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    opened_at: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=func.current_date()
    )
    closed_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    bank_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    account_holder: Mapped[str | None] = mapped_column(String(200), nullable=True)
    iban: Mapped[str | None] = mapped_column(String(34), nullable=True)
    bic: Mapped[str | None] = mapped_column(String(11), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    color: Mapped[str | None] = mapped_column(String(7), nullable=True)

    postings: Mapped[list["Posting"]] = relationship(
        "Posting", back_populates="account", cascade="all, delete-orphan"
    )

    @property
    def opening_balance(self) -> object | None:
        return getattr(self, "_opening_balance", None)

    @opening_balance.setter
    def opening_balance(self, value: object | None) -> None:
        self._opening_balance = value

    @property
    def balance_pln(self) -> int:
        return getattr(self, "_balance", 0)

    @property
    def balance_source(self) -> int:
        return getattr(self, "_balance_source", 0)

    @property
    def can_change_currency(self) -> bool:
        return getattr(self, "_can_change_currency", False)

    @can_change_currency.setter
    def can_change_currency(self, value: bool) -> None:
        self._can_change_currency = value

    @property
    def credit_card(self) -> _credit_card_models.CreditCard | None:
        # Attached by the account query/write, never a lazy query during serialization.
        return getattr(self, "_card_profile", None)

    @credit_card.setter
    def credit_card(self, value: _credit_card_models.CreditCard | None) -> None:
        self._card_profile = value


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        Index(
            "uq_opening_balance_category_owner",
            "user_id",
            unique=True,
            postgresql_where=text("source = 'opening_balance'"),
        ),
        CheckConstraint(
            "color IS NULL OR color ~ '^#[0-9A-F]{6}$'",
            name="ck_categories_color_hex",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    color: Mapped[str | None] = mapped_column(String(7), nullable=True)

    parent: Mapped["Category | None"] = relationship(
        "Category", remote_side="Category.id", backref="children"
    )
    postings: Mapped[list["Posting"]] = relationship("Posting", back_populates="category")


class FinanceSettings(Base):
    __tablename__ = "finance_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    payday_day: Mapped[int] = mapped_column(nullable=False, default=10)
    payday_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    forecast_horizon_days: Mapped[int] = mapped_column(nullable=False, default=30)
    overdue_grace_days: Mapped[int] = mapped_column(nullable=False, default=3)


class ScheduledFinanceItem(Base):
    __tablename__ = "scheduled_finance_items"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    cadence: Mapped[str] = mapped_column(String(20), nullable=False, default="monthly")
    due_month: Mapped[int | None] = mapped_column(nullable=True)
    due_day: Mapped[int] = mapped_column(nullable=False)
    amount_method: Mapped[str] = mapped_column(String(20), nullable=False)
    fixed_amount_pln: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    account: Mapped["Account"] = relationship("Account")
    category: Mapped["Category"] = relationship("Category")


class ConditionalRecurringObligation(Base):
    """A declared native-currency obligation, deliberately outside the ledger."""

    __tablename__ = "conditional_recurring_obligations"
    __table_args__ = (
        CheckConstraint(
            "cadence IN ('monthly', 'annual')", name="ck_conditional_obligation_cadence"
        ),
        CheckConstraint(
            "(cadence = 'monthly' AND due_month IS NULL) "
            "OR (cadence = 'annual' AND due_month IS NOT NULL AND due_month BETWEEN 1 AND 12)",
            name="ck_conditional_obligation_due_month",
        ),
        CheckConstraint("due_day BETWEEN 1 AND 28", name="ck_conditional_obligation_due_day"),
        CheckConstraint(
            "condition_state IN ('unknown', 'satisfied', 'not_satisfied')",
            name="ck_conditional_obligation_condition_state",
        ),
        CheckConstraint(
            "primary_currency IN ('PLN', 'EUR', 'USD') "
            "AND fallback_currency IN ('PLN', 'EUR', 'USD')",
            name="ck_conditional_obligation_currency",
        ),
        CheckConstraint(
            "primary_amount_minor > 0 AND (fallback_amount_minor IS NULL OR fallback_amount_minor > 0)",
            name="ck_conditional_obligation_amount",
        ),
        CheckConstraint(
            "primary_account_id <> fallback_account_id",
            name="ck_conditional_obligation_distinct_accounts",
        ),
        ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["primary_account_id", "user_id"],
            ["accounts.id", "accounts.user_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["fallback_account_id", "user_id"],
            ["accounts.id", "accounts.user_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["import_evidence_id", "user_id"],
            ["bank_import_evidence.id", "bank_import_evidence.user_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "user_id",
            "import_evidence_id",
            name="uq_conditional_obligation_owner_import_evidence",
        ),
        Index("ix_conditional_obligation_owner_active", "user_id", "is_active"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    condition_key: Mapped[str] = mapped_column(String(100), nullable=False)
    condition_state: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    cadence: Mapped[str] = mapped_column(String(20), nullable=False, default="monthly")
    due_month: Mapped[int | None] = mapped_column(nullable=True)
    due_day: Mapped[int] = mapped_column(nullable=False)
    primary_account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    primary_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    primary_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    fallback_account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    fallback_amount_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fallback_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    import_evidence_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CategoryBudget(Base):
    __tablename__ = "category_budgets"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount_pln: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (
        CheckConstraint("amount_pln > 0", name="ck_category_budget_amount"),
        UniqueConstraint("user_id", "category_id", name="uq_category_budget_user_category"),
        UniqueConstraint("id", "user_id", name="uq_category_budget_id_owner"),
    )

    category: Mapped["Category"] = relationship("Category")


class ActualImportMapping(Base):
    __tablename__ = "actual_import_mappings"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actual_id: Mapped[str] = mapped_column(String(255), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "entity_type", "actual_id", name="uq_actual_import_mapping"),
    )



class BalanceReconciliationRecord(Base):
    __tablename__ = "balance_reconciliation_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["account_id", "user_id"], ["accounts.id", "accounts.user_id"],
            ondelete="RESTRICT",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    ledger_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    statement_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)




class BudgetHistoryStart(Base):
    __tablename__ = "budget_history_start"
    __table_args__ = (
        CheckConstraint("id = '00000000-0000-0000-0000-000000000001'", name="ck_budget_history_singleton"),
    )
    effective_month: Mapped[date] = mapped_column(Date, nullable=False)


class CategoryBudgetVersion(Base):
    __tablename__ = "category_budget_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["budget_id", "user_id"], ["category_budgets.id", "category_budgets.user_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("budget_id", "effective_month", name="uq_budget_version_month"),
        CheckConstraint(
            "amount_pln IS NULL OR amount_pln > 0", name="ck_budget_version_amount"
        ),
        CheckConstraint(
            "EXTRACT(DAY FROM effective_month) = 1", name="ck_budget_version_first_day"
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    budget_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    effective_month: Mapped[date] = mapped_column(Date, nullable=False)
    amount_pln: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class FinancialTransaction(Base):
    __tablename__ = "financial_transactions"
    __table_args__ = (UniqueConstraint("id", "user_id", name="uq_financial_transaction_id_owner"),)

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, server_default=func.current_date())
    description: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    is_pending: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(50), nullable=False, default="human")
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")

    postings: Mapped[list["Posting"]] = relationship(
        "Posting", back_populates="transaction", cascade="all, delete-orphan"
    )
    date_metadata: Mapped["TransactionDateMetadata | None"] = relationship(
        back_populates="transaction", uselist=False, lazy="selectin", passive_deletes="all"
    )

    annotation_record: Mapped[TransactionAnnotation | None] = relationship(
        lazy="raise", uselist=False, viewonly=True
    )
    finance_taglinks: Mapped[list[TransactionTag]] = relationship(lazy="raise", viewonly=True)

    @property
    def annotations(self) -> object:
        return self.__dict__.get("_annotations")

    @property
    def effective_description(self) -> str:
        record = self.__dict__.get("annotation_record")
        return (
            record.display_description
            if record and record.display_description
            else self.description
        )

    @property
    def assignment_origin(self) -> object:
        """Optional batched read projection, deliberately not a mapped ledger column."""
        return self.__dict__.get("_assignment_origin")

    @assignment_origin.setter
    def assignment_origin(self, value: object) -> None:
        self.__dict__["_assignment_origin"] = value


class TransactionDateMetadata(Base):
    """Explicit date evidence, never inferred from the legacy transaction date."""

    __tablename__ = "transaction_date_metadata"
    __table_args__ = (
        CheckConstraint(
            "(purchase_date IS NULL) = (purchase_date_source IS NULL)",
            name="ck_transaction_purchase_date_pair",
        ),
        CheckConstraint(
            "(booking_date IS NULL) = (booking_date_source IS NULL)",
            name="ck_transaction_booking_date_pair",
        ),
        CheckConstraint(
            "purchase_date_source IN ('manual','bank','document','import')",
            name="ck_transaction_purchase_source",
        ),
        CheckConstraint(
            "booking_date_source IN ('manual','bank','document','import')",
            name="ck_transaction_booking_source",
        ),
        CheckConstraint("version > 0", name="ck_transaction_date_version"),
        Index("ix_transaction_date_user_purchase", "user_id", "purchase_date"),
        Index("ix_transaction_date_user_booking", "user_id", "booking_date"),
    )

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transactions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_date_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    booking_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    booking_date_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    version: Mapped[int] = mapped_column(nullable=False, default=1, server_default="1")
    transaction: Mapped["FinancialTransaction"] = relationship(back_populates="date_metadata")


class LoanAgreement(Base):
    __tablename__ = "loan_agreements"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False
    )
    payment_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        CheckConstraint("account_id <> payment_account_id", name="ck_loan_distinct_accounts"),
        UniqueConstraint("account_id", name="uq_loan_agreement_account"),
        UniqueConstraint("id", "user_id", name="uq_loan_agreement_owner"),
        ForeignKeyConstraint(
            ["active_schedule_revision_id", "user_id", "id"],
            [
                "loan_schedule_revisions.id",
                "loan_schedule_revisions.user_id",
                "loan_schedule_revisions.loan_id",
            ],
            name="fk_loan_active_schedule_revision",
            use_alter=True,
            ondelete="RESTRICT",
        ),
    )
    active_schedule_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class LoanInstallment(Base):
    __tablename__ = "loan_installments"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("loan_agreements.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    number: Mapped[int] = mapped_column(nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    principal_pln: Mapped[int] = mapped_column(BigInteger, nullable=False)
    interest_pln: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fees_pln: Mapped[int] = mapped_column(BigInteger, nullable=False)
    superseded_by_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        UniqueConstraint("id", "user_id", "loan_id", name="uq_loan_installment_owner_loan"),
        ForeignKeyConstraint(
            ["superseded_by_revision_id", "user_id", "loan_id"],
            [
                "loan_schedule_revisions.id",
                "loan_schedule_revisions.user_id",
                "loan_schedule_revisions.loan_id",
            ],
            name="fk_loan_installment_superseded_revision",
            use_alter=True,
            ondelete="RESTRICT",
        ),
        UniqueConstraint("loan_id", "number", name="uq_loan_installment_number"),
        CheckConstraint("number > 0", name="ck_loan_installment_number"),
        CheckConstraint(
            "principal_pln >= 0 AND interest_pln >= 0 AND fees_pln >= 0",
            name="ck_loan_installment_components",
        ),
        CheckConstraint(
            "principal_pln + interest_pln + fees_pln > 0", name="ck_loan_installment_total"
        ),
        CheckConstraint(
            "principal_pln + interest_pln + fees_pln <= 9007199254740991",
            name="ck_loan_installment_safe_total",
        ),
    )


class LoanPaymentLink(Base):
    __tablename__ = "loan_payment_links"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    installment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("loan_installments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transactions.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )


class FinancialDocument(Base):
    __tablename__ = "financial_documents"
    __table_args__ = (
        CheckConstraint(
            "kind IS NULL OR kind IN ('invoice', 'receipt')", name="ck_financial_document_kind"
        ),
        CheckConstraint(
            "review IN ('draft', 'approved', 'rejected')", name="ck_financial_document_review"
        ),
        CheckConstraint(
            "declaration IN ('unknown', 'payable', 'declared_paid')",
            name="ck_financial_document_declaration",
        ),
        CheckConstraint(
            "lifecycle IN ('active', 'archived', 'cancelled')",
            name="ck_financial_document_lifecycle",
        ),
        CheckConstraint(
            "recurring_decision IS NULL OR recurring_decision = 'separate'",
            name="ck_financial_document_recurring_decision",
        ),
        CheckConstraint(
            "currency IS NULL OR currency IN ('PLN', 'EUR', 'USD')",
            name="ck_financial_document_currency",
        ),
        CheckConstraint(
            "total_minor IS NULL OR (total_minor > 0 AND total_minor <= 9007199254740991)",
            name="ck_financial_document_total_minor",
        ),
        CheckConstraint("version >= 1", name="ck_financial_document_version"),
        CheckConstraint(
            "review <> 'approved' OR (kind IS NOT NULL AND supplier_name IS NOT NULL "
            "AND description IS NOT NULL AND total_minor IS NOT NULL AND currency IS NOT NULL)",
            name="ck_financial_document_approved_complete",
        ),
        Index("ix_financial_documents_user_due_date", "user_id", "due_date"),
        Index("ix_financial_documents_user_review", "user_id", "review"),
        Index("ix_financial_documents_user_lifecycle", "user_id", "lifecycle"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    supplier_tax_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    sale_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payee_iban: Mapped[str | None] = mapped_column(String(34), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="RESTRICT"), nullable=True
    )
    payment_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=True
    )
    total_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    review: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", server_default="draft"
    )
    declaration: Mapped[str] = mapped_column(
        String(20), nullable=False, default="unknown", server_default="unknown"
    )
    lifecycle: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default="active"
    )
    recurring_decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    version: Mapped[int] = mapped_column(nullable=False, default=1, server_default="1")


class FinancialDocumentSource(Base):
    __tablename__ = "financial_document_sources"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_financial_document_source_document"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    financial_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_documents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="RESTRICT"),
        nullable=False,
    )


class DocumentPaymentAllocation(Base):
    __tablename__ = "document_payment_allocations"
    __table_args__ = (
        UniqueConstraint(
            "financial_document_id", "posting_id", name="uq_document_payment_allocation"
        ),
        CheckConstraint("amount_minor > 0", name="ck_document_payment_allocation_amount"),
        CheckConstraint(
            "amount_minor <= 9007199254740991", name="ck_document_payment_allocation_safe_amount"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    financial_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_documents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    posting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("postings.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)


class RecurringOccurrenceResolution(Base):
    """An explicit decision about one scheduled occurrence and at most one payment."""

    __tablename__ = "recurring_occurrence_resolutions"
    __table_args__ = (
        UniqueConstraint("user_id", "scheduled_item_id", "occurrence_date", name="uq_recurring_resolution_occurrence"),
        UniqueConstraint("transaction_id", name="uq_recurring_resolution_transaction"),
        CheckConstraint(
            "(decision = 'linked' AND transaction_id IS NOT NULL) OR "
            "(decision = 'not_performed' AND transaction_id IS NULL)",
            name="ck_recurring_resolution_decision",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    scheduled_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scheduled_finance_items.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    occurrence_date: Mapped[date] = mapped_column(Date, nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("financial_transactions.id", ondelete="RESTRICT"),
        nullable=True,
    )


class RecurringOccurrenceCoverage(Base):
    __tablename__ = "recurring_occurrence_coverages"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "scheduled_item_id",
            "occurrence_date",
            name="uq_recurring_coverage_occurrence",
        ),
        UniqueConstraint("financial_document_id", name="uq_recurring_coverage_document"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    scheduled_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("scheduled_finance_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    occurrence_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    financial_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_documents.id", ondelete="RESTRICT"),
        nullable=False,
    )


class TransactionCategorizationState(Base):
    """Approval evidence, not another financial amount source."""

    __tablename__ = "transaction_categorization_states"
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_categorization_version"),
        CheckConstraint("source = 'manual'", name="ck_categorization_source"),
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transactions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    version: Mapped[int] = mapped_column(nullable=False)
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="manual")
    before_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    after_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class FinanceCommandReceipt(Base):
    __tablename__ = "finance_command_receipts"
    __table_args__ = (
        UniqueConstraint("user_id", "action", "key", name="uq_finance_command_receipt"),
        UniqueConstraint("id", "user_id", name="uq_finance_command_receipt_owner"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    result_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    version: Mapped[int | None] = mapped_column(nullable=True)
    response_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)


class Posting(Base):
    __tablename__ = "postings"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("financial_transactions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    source_amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PLN")
    base_amount_pln: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fx_rate: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=1.0)
    fx_rate_source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    is_budget_impact: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        CheckConstraint("direction IN ('debit', 'credit')", name="ck_posting_direction"),
    )

    transaction: Mapped["FinancialTransaction"] = relationship(
        "FinancialTransaction", back_populates="postings"
    )
    account: Mapped["Account"] = relationship("Account", back_populates="postings")
    category: Mapped["Category"] = relationship("Category", back_populates="postings")


from app.finance import person_models as _person_models  # noqa: F401 - register metadata


class LoanDocumentLink(Base):
    __tablename__ = "loan_document_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loan_id", "user_id"],
            ["loan_agreements.id", "loan_agreements.user_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["document_id", "user_id"], ["documents.id", "documents.user_id"], ondelete="CASCADE"
        ),
        UniqueConstraint("document_id", name="uq_loan_link_document"),
        CheckConstraint("ordinal IS NULL OR ordinal >= 0", name="ck_loan_link_ordinal"),
        Index("ix_loan_links_owner_loan", "user_id", "loan_id"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    loan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    source_sha256: Mapped[str] = mapped_column(String(64))
    reference_key: Mapped[str | None] = mapped_column(String(64))
    # Zero is the original agreement. Null is an annex without a reliable number.
    ordinal: Mapped[int | None] = mapped_column()


class PayoffPlan(Base):
    __tablename__ = "payoff_plans"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_payoff_plan_owner"),
        UniqueConstraint("user_id", "request_id", name="uq_payoff_plan_request"),
        Index(
            "uq_payoff_active_owner", "user_id", unique=True, postgresql_where=text("archived_on IS NULL")
        ),
        CheckConstraint("strategy IN ('avalanche','snowball')", name="ck_payoff_strategy"),
        CheckConstraint("version > 0", name="ck_payoff_version"),
    )
    user_id: Mapped[uuid.UUID]
    request_id: Mapped[uuid.UUID]
    fingerprint: Mapped[str] = mapped_column(String(64))
    strategy: Mapped[str] = mapped_column(String(16))
    start_month: Mapped[date]
    archived_on: Mapped[date | None]
    version: Mapped[int] = mapped_column(default=1)


class PayoffTarget(Base):
    __tablename__ = "payoff_targets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["plan_id", "user_id"], ["payoff_plans.id", "payoff_plans.user_id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["revision_id", "user_id", "loan_id"],
            [
                "loan_schedule_revisions.id",
                "loan_schedule_revisions.user_id",
                "loan_schedule_revisions.loan_id",
            ],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("plan_id", "month", "loan_id", name="uq_payoff_month_loan"),
        CheckConstraint("principal > 0 AND fee >= 0 AND confirmed >= 0", name="ck_payoff_amounts"),
    )
    user_id: Mapped[uuid.UUID]
    plan_id: Mapped[uuid.UUID]
    loan_id: Mapped[uuid.UUID]
    revision_id: Mapped[uuid.UUID]
    month: Mapped[date]
    principal: Mapped[int] = mapped_column(BigInteger)
    fee: Mapped[int] = mapped_column(BigInteger)
    confirmed: Mapped[int] = mapped_column(BigInteger, default=0)
