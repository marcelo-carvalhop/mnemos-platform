"""Provas: questões, catálogo do Sisu, objetivos, sessões, respostas, estimativas.

Revision ID: 0030_provas
Revises: 0029_email_code
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0030_provas"
down_revision = "0029_email_code"
branch_labels = None
depends_on = None

_ID = sa.String(36)


def upgrade() -> None:
    op.create_table(
        "exam_questions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("exam", sa.String(20), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="multiple_choice"),
        sa.Column("origin", sa.String(20), nullable=False, server_default="official"),
        sa.Column("based_on", JSONB(), nullable=False, server_default="[]"),
        sa.Column("area", sa.String(20), nullable=False),
        sa.Column("language", sa.String(10), nullable=True),
        sa.Column("subject", sa.String(30), nullable=True),
        sa.Column("topic", sa.String(60), nullable=True),
        sa.Column("formats", JSONB(), nullable=False, server_default="[]"),
        sa.Column("context", sa.Text(), nullable=True),
        sa.Column("stem", sa.Text(), nullable=True),
        sa.Column("alternatives", JSONB(), nullable=False),
        sa.Column("answer", sa.String(2), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("trap", sa.Text(), nullable=True),
        sa.Column("card_front", sa.Text(), nullable=True),
        sa.Column("card_back", sa.Text(), nullable=True),
        sa.Column("irt_a", sa.Float(), nullable=True),
        sa.Column("irt_b", sa.Float(), nullable=True),
        sa.Column("irt_c", sa.Float(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("classified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_exam_questions_pick", "exam_questions", ["exam", "area", "subject", "topic"]
    )
    op.create_index("ix_exam_questions_year", "exam_questions", ["exam", "year", "number"])

    op.create_table(
        "sisu_courses",
        sa.Column("id", sa.String(160), primary_key=True),
        sa.Column("sisu_year", sa.Integer(), nullable=False),
        sa.Column("sisu_code", sa.String(20), nullable=False),
        sa.Column("institution", sa.String(200), nullable=False),
        sa.Column("institution_short", sa.String(40), nullable=False),
        sa.Column("campus", sa.String(200), nullable=False),
        sa.Column("city", sa.String(120), nullable=False),
        sa.Column("state", sa.String(2), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("degree", sa.String(40), nullable=False),
        sa.Column("shift", sa.String(40), nullable=False),
        sa.Column("seats", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("weights", JSONB(), nullable=False),
        sa.Column("minimums", JSONB(), nullable=False, server_default="{}"),
        sa.Column("cutoffs", JSONB(), nullable=False, server_default="{}"),
        sa.Column("cutoffs_detail", JSONB(), nullable=False, server_default="[]"),
        sa.Column("search", sa.Text(), nullable=False),
    )
    op.create_index("ix_sisu_courses_state", "sisu_courses", ["state", "institution_short"])

    op.create_table(
        "study_goals",
        sa.Column("id", _ID, primary_key=True),
        sa.Column("user_id", _ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("exam", sa.String(20), nullable=False, server_default="enem"),
        sa.Column("course_id", sa.String(160), sa.ForeignKey("sisu_courses.id"), nullable=True),
        sa.Column(
            "second_course_id", sa.String(160), sa.ForeignKey("sisu_courses.id"), nullable=True
        ),
        sa.Column("modality", sa.String(10), nullable=False, server_default="ampla"),
        sa.Column("exam_date", sa.Date(), nullable=True),
        sa.Column("hours_per_week", sa.SmallInteger(), nullable=False, server_default="6"),
        sa.Column("days", JSONB(), nullable=False, server_default="[]"),
        sa.Column("language", sa.String(10), nullable=False, server_default="ingles"),
        sa.Column("prior_score", sa.Float(), nullable=True),
        sa.Column("start_mode", sa.String(12), nullable=False, server_default="diagnostic"),
        sa.Column("self_levels", JSONB(), nullable=False, server_default="{}"),
        sa.Column("essay_estimate", sa.Float(), nullable=True),
        sa.Column("weight_overrides", JSONB(), nullable=False, server_default="{}"),
        sa.Column("errors_to_cards", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("reminder", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("errors_deck_id", _ID, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_study_goals_user", "study_goals", ["user_id", "created_at"])
    op.create_index("ix_study_goals_cohort", "study_goals", ["exam", "course_id", "modality"])

    op.create_table(
        "study_sessions",
        sa.Column("id", _ID, primary_key=True),
        sa.Column("user_id", _ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("goal_id", _ID, sa.ForeignKey("study_goals.id"), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("topic", sa.String(60), nullable=True),
        sa.Column("question_ids", JSONB(), nullable=False),
        sa.Column("reasons", JSONB(), nullable=False, server_default="{}"),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estimate_before", sa.Float(), nullable=True),
    )
    op.create_index("ix_study_sessions_user_day", "study_sessions", ["user_id", "day"])

    op.create_table(
        "question_attempts",
        sa.Column("id", _ID, primary_key=True),
        sa.Column("user_id", _ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("goal_id", _ID, sa.ForeignKey("study_goals.id"), nullable=False),
        sa.Column("session_id", _ID, sa.ForeignKey("study_sessions.id"), nullable=True),
        sa.Column("question_id", sa.String(64), sa.ForeignKey("exam_questions.id"), nullable=False),
        sa.Column("choice", sa.String(2), nullable=True),
        sa.Column("correct", sa.Boolean(), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("card_id", _ID, nullable=True),
    )
    op.create_index("ix_question_attempts_user", "question_attempts", ["user_id", "answered_at"])
    op.create_index(
        "ix_question_attempts_question", "question_attempts", ["question_id", "answered_at"]
    )
    op.create_index("ix_question_attempts_session", "question_attempts", ["session_id"])

    op.create_table(
        "goal_estimates",
        sa.Column("goal_id", _ID, sa.ForeignKey("study_goals.id"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("user_id", _ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("areas", JSONB(), nullable=False),
        sa.Column("weighted", sa.Float(), nullable=True),
        sa.Column("answered", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(12), nullable=False, server_default="accuracy"),
    )


def downgrade() -> None:
    op.drop_table("goal_estimates")
    op.drop_table("question_attempts")
    op.drop_table("study_sessions")
    op.drop_table("study_goals")
    op.drop_table("sisu_courses")
    op.drop_table("exam_questions")
