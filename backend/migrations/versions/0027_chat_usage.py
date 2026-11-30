"""Os tokens de cada resposta do chat.

Revision ID: 0027_chat_usage
Revises: 0026_waitlist_per_product
"""

import sqlalchemy as sa
from alembic import op

revision = "0027_chat_usage"
down_revision = "0026_waitlist_per_product"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_usage",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("model", sa.String(60), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("refused", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_usage_created", "chat_usage", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_chat_usage_created", table_name="chat_usage")
    op.drop_table("chat_usage")
