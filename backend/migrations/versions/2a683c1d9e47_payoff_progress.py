"""Owner-confirmed monthly principal goals, independent of the ledger."""

import sqlalchemy as sa
from alembic import op

revision = "2a683c1d9e47"
down_revision = "89d13a760bec"
branch_labels = None
depends_on = None


def _columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "payoff_plans",
        *_columns(),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("strategy", sa.String(16), nullable=False),
        sa.Column("start_month", sa.Date(), nullable=False),
        sa.Column("archived_on", sa.Date(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("id", "user_id", name="uq_payoff_plan_owner"),
        sa.UniqueConstraint("user_id", "request_id", name="uq_payoff_plan_request"),
        sa.CheckConstraint("strategy IN ('avalanche','snowball')", name="ck_payoff_strategy"),
        sa.CheckConstraint("version > 0", name="ck_payoff_version"),
    )
    op.create_index(
        "uq_payoff_active_owner",
        "payoff_plans",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("archived_on IS NULL"),
    )
    op.create_table(
        "payoff_targets",
        *_columns(),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("loan_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("principal", sa.BigInteger(), nullable=False),
        sa.Column("fee", sa.BigInteger(), nullable=False),
        sa.Column("confirmed", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["plan_id", "user_id"], ["payoff_plans.id", "payoff_plans.user_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["revision_id", "user_id", "loan_id"],
            [
                "loan_schedule_revisions.id",
                "loan_schedule_revisions.user_id",
                "loan_schedule_revisions.loan_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("plan_id", "month", "loan_id", name="uq_payoff_month_loan"),
        sa.CheckConstraint(
            "principal > 0 AND fee >= 0 AND confirmed >= 0", name="ck_payoff_amounts"
        ),
    )


def downgrade() -> None:
    op.execute("LOCK TABLE payoff_plans, payoff_targets IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM payoff_plans)")):
        raise RuntimeError("Zachowaj plany spłaty przed cofnięciem migracji.")
    op.drop_table("payoff_targets")
    op.drop_table("payoff_plans")
