"""AI credits wallet and payments (Asaas checkout)

Revision ID: 0020_ai_credits_payments
Revises: 0019_password_reset
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_ai_credits_payments"
down_revision = "0019_password_reset"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("ai_plan_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("generation_jobs", sa.Column("pages_read", sa.Integer(), nullable=True))
    op.create_table(
        "ai_credit_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("period_key", sa.String(7), nullable=False, server_default=""),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("ref", sa.String(80), nullable=False),
        sa.Column("note", sa.String(160), nullable=False, server_default=""),
        sa.Column("state", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_ai_credit_entries_user", "ai_credit_entries", ["user_id", "source", "period_key"]
    )
    op.create_index("ix_ai_credit_entries_ref", "ai_credit_entries", ["user_id", "ref"])
    op.create_table(
        "payment_checkouts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("product", sa.String(20), nullable=False),
        sa.Column("value_cents", sa.Integer(), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_checkout_id", sa.String(80), nullable=True, unique=True),
        sa.Column("provider_customer_id", sa.String(80), nullable=True),
        sa.Column("link", sa.Text(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_payment_checkouts_user", "payment_checkouts", ["user_id", "created_at"])
    op.create_table(
        "payment_events",
        sa.Column("id", sa.String(120), primary_key=True),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("payment_events")
    op.drop_index("ix_payment_checkouts_user", table_name="payment_checkouts")
    op.drop_table("payment_checkouts")
    op.drop_index("ix_ai_credit_entries_ref", table_name="ai_credit_entries")
    op.drop_index("ix_ai_credit_entries_user", table_name="ai_credit_entries")
    op.drop_table("ai_credit_entries")
    op.drop_column("generation_jobs", "pages_read")
    op.drop_column("users", "ai_plan_until")
