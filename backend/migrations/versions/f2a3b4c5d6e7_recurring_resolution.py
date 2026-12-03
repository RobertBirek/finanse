"""Persist explicit resolutions of recurring occurrences."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f2a3b4c5d6e7"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recurring_occurrence_resolutions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "scheduled_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("scheduled_finance_items.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("occurrence_date", sa.Date(), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("financial_transactions.id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "user_id",
            "scheduled_item_id",
            "occurrence_date",
            name="uq_recurring_resolution_occurrence",
        ),
        sa.UniqueConstraint("transaction_id", name="uq_recurring_resolution_transaction"),
        sa.CheckConstraint(
            "(decision = 'linked' AND transaction_id IS NOT NULL) OR (decision = 'not_performed' AND transaction_id IS NULL)",
            name="ck_recurring_resolution_decision",
        ),
    )
    op.create_index(
        "ix_recurring_occurrence_resolutions_user_id",
        "recurring_occurrence_resolutions",
        ["user_id"],
    )
    op.create_index(
        "ix_recurring_occurrence_resolutions_scheduled_item_id",
        "recurring_occurrence_resolutions",
        ["scheduled_item_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text("LOCK TABLE recurring_occurrence_resolutions IN ACCESS EXCLUSIVE MODE")
    )
    if connection.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM recurring_occurrence_resolutions)")):
        raise RuntimeError("Cannot downgrade while recurring occurrence resolutions exist")
    op.drop_table("recurring_occurrence_resolutions")
