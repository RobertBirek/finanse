"""Link import-created conditional obligations to one exact source evidence."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e6f7a8b9c0d1"
down_revision: str | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_bank_import_evidence_owner",
        "bank_import_evidence",
        ["id", "user_id"],
    )
    op.add_column(
        "conditional_recurring_obligations",
        sa.Column("import_evidence_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_conditional_obligation_import_evidence_owner",
        "conditional_recurring_obligations",
        "bank_import_evidence",
        ["import_evidence_id", "user_id"],
        ["id", "user_id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_conditional_obligation_owner_import_evidence",
        "conditional_recurring_obligations",
        ["user_id", "import_evidence_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text("LOCK TABLE conditional_recurring_obligations IN ACCESS EXCLUSIVE MODE")
    )
    if connection.scalar(
        sa.text(
            "SELECT EXISTS ("
            "SELECT 1 FROM conditional_recurring_obligations "
            "WHERE import_evidence_id IS NOT NULL)"
        )
    ):
        raise RuntimeError("Cannot downgrade while import-linked conditional obligations exist")
    op.drop_constraint(
        "uq_conditional_obligation_owner_import_evidence",
        "conditional_recurring_obligations",
        type_="unique",
    )
    op.drop_constraint(
        "fk_conditional_obligation_import_evidence_owner",
        "conditional_recurring_obligations",
        type_="foreignkey",
    )
    op.drop_column("conditional_recurring_obligations", "import_evidence_id")
    op.drop_constraint(
        "uq_bank_import_evidence_owner",
        "bank_import_evidence",
        type_="unique",
    )
