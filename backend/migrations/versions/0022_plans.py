"""Plans: free (deck limit, no credits), Essencial, Com IA; courtesy for existing accounts

Revision ID: 0022_plans
Revises: 0021_admin
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_plans"
down_revision = "0021_admin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("essential_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "users", sa.Column("complimentary_until", sa.DateTime(timezone=True), nullable=True)
    )
    # Quem já tinha conta continua com o plano com IA, de cortesia, até a
    # equipe decidir encerrar (uma data aqui).
    op.execute(
        "UPDATE users SET complimentary_until = '2100-01-01T00:00:00+00:00' WHERE email IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("users", "complimentary_until")
    op.drop_column("users", "essential_until")
