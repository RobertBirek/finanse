"""Preserve monthly budget versions from the deployment month."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f1a2b3c4d5e6"
down_revision = "f0a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "budget_history_start",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("effective_month", sa.Date(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "id = '00000000-0000-0000-0000-000000000001'", name="ck_budget_history_singleton"
        ),
    )
    op.execute(
        sa.text(
            "INSERT INTO budget_history_start (id, effective_month) VALUES ('00000000-0000-0000-0000-000000000001', date_trunc('month', CURRENT_DATE)::date)"
        )
    )
    op.create_unique_constraint(
        "uq_category_budget_id_owner", "category_budgets", ["id", "user_id"]
    )
    op.create_table(
        "category_budget_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("budget_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("effective_month", sa.Date(), nullable=False),
        sa.Column("amount_pln", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["budget_id", "user_id"],
            ["category_budgets.id", "category_budgets.user_id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("budget_id", "effective_month", name="uq_budget_version_month"),
        sa.CheckConstraint("amount_pln IS NULL OR amount_pln > 0", name="ck_budget_version_amount"),
        sa.CheckConstraint(
            "EXTRACT(DAY FROM effective_month) = 1", name="ck_budget_version_first_day"
        ),
    )
    op.create_index("ix_category_budget_versions_user_id", "category_budget_versions", ["user_id"])
    op.create_index(
        "ix_category_budget_versions_budget_id", "category_budget_versions", ["budget_id"]
    )
    op.execute(
        sa.text(
            "INSERT INTO category_budget_versions (id, user_id, budget_id, effective_month, amount_pln) "
            "SELECT gen_random_uuid(), user_id, id, date_trunc('month', CURRENT_DATE)::date, amount_pln "
            "FROM category_budgets"
        )
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE category_budget_versions IN ACCESS EXCLUSIVE MODE"))
    if connection.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM category_budget_versions)")):
        raise RuntimeError("Cannot downgrade while budget history exists")
    op.drop_table("category_budget_versions")
    op.drop_table("budget_history_start")
    op.drop_constraint("uq_category_budget_id_owner", "category_budgets", type_="unique")
