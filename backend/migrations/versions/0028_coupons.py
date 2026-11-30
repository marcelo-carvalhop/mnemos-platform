"""Cupons de desconto e quem usou cada um.

Revision ID: 0028_coupons
Revises: 0027_chat_usage
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0028_coupons"
down_revision = "0027_chat_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coupons",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("description", sa.String(200), nullable=False, server_default=""),
        sa.Column("prices", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("redeem_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("months", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_redemptions", sa.Integer(), nullable=True),
        sa.Column("featured", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "coupon_redemptions",
        sa.Column("coupon_code", sa.String(40), sa.ForeignKey("coupons.code"), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("benefit_until", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_coupon_redemptions_user", "coupon_redemptions", ["user_id", "benefit_until"]
    )
    op.add_column("payment_checkouts", sa.Column("coupon_code", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("payment_checkouts", "coupon_code")
    op.drop_index("ix_coupon_redemptions_user", table_name="coupon_redemptions")
    op.drop_table("coupon_redemptions")
    op.drop_table("coupons")
