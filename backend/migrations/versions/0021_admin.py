"""Admin: sessions, append-only admin log, test accounts on the Asaas sandbox

Revision ID: 0021_admin
Revises: 0020_ai_credits_payments
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_admin"
down_revision = "0020_ai_credits_payments"
branch_labels = None
depends_on = None

_IMMUTABLE = """
CREATE OR REPLACE FUNCTION admin_events_immutable() RETURNS trigger AS $fn$
BEGIN
  RAISE EXCEPTION 'the admin log is append-only: % is not allowed', TG_OP;
END;
$fn$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("payments_sandbox", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("users", sa.Column("admin_totp_secret", sa.String(64), nullable=True))
    op.add_column("users", sa.Column("admin_totp_last", sa.BigInteger(), nullable=True))

    op.add_column(
        "payment_checkouts",
        sa.Column("environment", sa.String(12), nullable=False, server_default="production"),
    )
    op.add_column("payment_checkouts", sa.Column("provider_payment_id", sa.String(80)))
    op.add_column("payment_checkouts", sa.Column("billing_type", sa.String(20)))
    op.add_column("payment_checkouts", sa.Column("net_cents", sa.Integer()))
    op.add_column(
        "payment_checkouts", sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_payment_checkouts_provider_payment_id", "payment_checkouts", ["provider_payment_id"]
    )
    op.add_column(
        "payment_events",
        sa.Column("environment", sa.String(12), nullable=False, server_default="production"),
    )
    # Até aqui só existia o sandbox: tudo o que já foi comprado foi teste.
    op.execute("UPDATE payment_checkouts SET environment = 'sandbox'")
    op.execute("UPDATE payment_events SET environment = 'sandbox'")

    op.create_table(
        "admin_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "admin_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("actor_id", sa.String(36), nullable=True),
        sa.Column("actor_label", sa.String(320), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=True),
        sa.Column("target_label", sa.String(320), nullable=False, server_default=""),
        sa.Column("detail", sa.Text(), nullable=False, server_default=""),
        sa.Column("ip", sa.String(64), nullable=False, server_default=""),
        sa.Column("user_agent", sa.String(200), nullable=False, server_default=""),
    )
    op.create_index("ix_admin_events_at", "admin_events", ["at"])
    op.create_index("ix_admin_events_target", "admin_events", ["target_id", "at"])
    op.execute(_IMMUTABLE)
    op.execute(
        "CREATE TRIGGER admin_events_no_update_delete "
        "BEFORE UPDATE OR DELETE ON admin_events "
        "FOR EACH ROW EXECUTE FUNCTION admin_events_immutable()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS admin_events_no_update_delete ON admin_events")
    op.execute("DROP FUNCTION IF EXISTS admin_events_immutable()")
    op.drop_index("ix_admin_events_target", table_name="admin_events")
    op.drop_index("ix_admin_events_at", table_name="admin_events")
    op.drop_table("admin_events")
    op.drop_table("admin_sessions")
    op.drop_column("payment_events", "environment")
    op.drop_index("ix_payment_checkouts_provider_payment_id", table_name="payment_checkouts")
    for column in (
        "refunded_at",
        "net_cents",
        "billing_type",
        "provider_payment_id",
        "environment",
    ):
        op.drop_column("payment_checkouts", column)
    for column in ("admin_totp_last", "admin_totp_secret", "payments_sandbox"):
        op.drop_column("users", column)
