"""Confirmação do e-mail por código: conta as tentativas erradas.

Revision ID: 0029_email_code
Revises: 0028_coupons
"""

import sqlalchemy as sa
from alembic import op

revision = "0029_email_code"
down_revision = "0028_coupons"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("email_verification_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    # Os links pendentes (de antes do código) deixam de valer: o hash guardado
    # era de um link, e nenhum código confere com ele. Quem estava pendente
    # pede um código novo ao se cadastrar de novo ou pelo "mandar de novo".


def downgrade() -> None:
    op.drop_column("users", "email_verification_attempts")
