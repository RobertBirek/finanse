"""Remember explicitly chosen expense categories for statement recipients."""

import sqlalchemy as sa
from alembic import op

revision = "72af304de698"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bank_import_recipient_hints",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("recipient_key", sa.String(64), nullable=False),
        sa.Column(
            "category_id",
            sa.Uuid(),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("user_id", "recipient_key", name="uq_import_recipient_hint"),
    )
    op.create_index(
        "ix_bank_import_recipient_hints_user_id", "bank_import_recipient_hints", ["user_id"]
    )


def downgrade() -> None:
    op.execute("LOCK TABLE bank_import_recipient_hints IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM bank_import_recipient_hints)")):
        raise RuntimeError("Zachowaj zapisane podpowiedzi odbiorców przed cofnięciem migracji.")
    op.drop_table("bank_import_recipient_hints")
