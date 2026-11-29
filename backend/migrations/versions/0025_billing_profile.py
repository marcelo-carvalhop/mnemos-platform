"""Billing profile (name + CPF, asked once) and the Asaas customer per environment

Revision ID: 0025_billing_profile
Revises: 0024_cancel_renewal
"""

import sqlalchemy as sa
from alembic import op

revision = "0025_billing_profile"
down_revision = "0024_cancel_renewal"
branch_labels = None
depends_on = None

COLUMNS = (
    ("billing_name", sa.String(160)),
    ("billing_cpf", sa.String(11)),
    ("asaas_customer_id", sa.String(80)),
    ("asaas_sandbox_customer_id", sa.String(80)),
)


def upgrade() -> None:
    for name, kind in COLUMNS:
        op.add_column("users", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("users", name)
