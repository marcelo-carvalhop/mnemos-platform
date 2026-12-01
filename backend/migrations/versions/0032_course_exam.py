"""Cursos com prova própria: qual é a prova (ex.: "psum" da Unit).

Revision ID: 0032_course_exam
Revises: 0031_course_admission
"""

import sqlalchemy as sa
from alembic import op

revision = "0032_course_exam"
down_revision = "0031_course_admission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sisu_courses", sa.Column("exam", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("sisu_courses", "exam")
