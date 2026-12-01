"""Cursos fora do Sisu: como se entra (Sisu ou vestibular próprio) e o aviso.

Revision ID: 0031_course_admission
Revises: 0030_provas
"""

import sqlalchemy as sa
from alembic import op

revision = "0031_course_admission"
down_revision = "0030_provas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sisu_courses",
        sa.Column("admission", sa.String(20), nullable=False, server_default="sisu"),
    )
    op.add_column("sisu_courses", sa.Column("admission_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("sisu_courses", "admission_note")
    op.drop_column("sisu_courses", "admission")
