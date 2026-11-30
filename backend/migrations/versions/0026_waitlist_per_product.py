"""Avise-me por produto: o mesmo e-mail pode pedir o plano e o terminal.

Revision ID: 0026_waitlist_per_product
Revises: 0025_billing_profile
"""

from alembic import op

revision = "0026_waitlist_per_product"
down_revision = "0025_billing_profile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("waitlist_pkey", "waitlist", type_="primary")
    op.create_primary_key("waitlist_pkey", "waitlist", ["email", "plan"])


def downgrade() -> None:
    op.execute(
        "DELETE FROM waitlist a USING waitlist b WHERE a.email = b.email AND a.plan > b.plan"
    )
    op.drop_constraint("waitlist_pkey", "waitlist", type_="primary")
    op.create_primary_key("waitlist_pkey", "waitlist", ["email"])
