"""a link to set a new password ("esqueci minha senha")

Revision ID: 0019_password_reset
Revises: 0018_pairing_takeover
"""

import sqlalchemy as sa
from alembic import op

revision = "0019_password_reset"
down_revision = "0018_pairing_takeover"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_reset_hash", sa.String(64), nullable=True))
    op.add_column(
        "users", sa.Column("password_reset_sent_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "password_reset_sent_at")
    op.drop_column("users", "password_reset_hash")
