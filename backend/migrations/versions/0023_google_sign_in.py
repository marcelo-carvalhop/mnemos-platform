"""Google sign-in: the Google account linked to a user

Revision ID: 0023_google_sign_in
Revises: 0022_plans
"""

import sqlalchemy as sa
from alembic import op

revision = "0023_google_sign_in"
down_revision = "0022_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(255), nullable=True))
    op.create_unique_constraint("uq_users_google_sub", "users", ["google_sub"])


def downgrade() -> None:
    op.drop_constraint("uq_users_google_sub", "users", type_="unique")
    op.drop_column("users", "google_sub")
