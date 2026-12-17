"""Owner-confirmed loan documents. Existing documents remain unassigned."""

import sqlalchemy as sa
from alembic import op

revision = "89d13a760bec"
down_revision = "72af304de698"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "loan_document_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("loan_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("reference_key", sa.String(64)),
        sa.Column("ordinal", sa.Integer()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["loan_id", "user_id"],
            ["loan_agreements.id", "loan_agreements.user_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "user_id"], ["documents.id", "documents.user_id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("document_id", name="uq_loan_link_document"),
        sa.CheckConstraint("ordinal IS NULL OR ordinal >= 0", name="ck_loan_link_ordinal"),
    )
    op.create_index("ix_loan_links_owner_loan", "loan_document_links", ["user_id", "loan_id"])


def downgrade() -> None:
    op.execute("LOCK TABLE loan_document_links IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM loan_document_links)")):
        raise RuntimeError("Zachowaj powiązania dokumentów przed cofnięciem migracji.")
    op.drop_table("loan_document_links")
