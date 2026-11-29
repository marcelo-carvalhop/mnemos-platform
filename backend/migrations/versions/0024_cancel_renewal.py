"""Cancel a subscription's renewal (keeps the plan until the paid period ends)

Revision ID: 0024_cancel_renewal
Revises: 0023_google_sign_in
"""

import sqlalchemy as sa
from alembic import op

revision = "0024_cancel_renewal"
down_revision = "0023_google_sign_in"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("renewal_canceled_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "renewal_canceled_at")
