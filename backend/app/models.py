"""Server tables (§5.5).

Every row carries `user_id`, because ownership is enforced server-side: ids are
client-generated (§5.7), so an id proves identity and never authorisation.

Every synced row also carries `server_seq` — the pull cursor of §6.2, assigned
by the server, never by a device clock.
"""

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# Client-generated UUIDv7, stored as text so SQLite-backed tests and Postgres
# agree on representation.
_ID = String(36)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    email: Mapped[str | None] = mapped_column(String(320), unique=True, nullable=True)
    # The invite the account signed up with; null for accounts from before
    # invites were tracked, and on an open server.
    invite_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("invites.id"), nullable=True, index=True
    )

    # Null during the anonymous period (§8.1): the row is a real user from
    # first launch, it simply has no way to sign in yet.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Null until the person types the code we emailed. With
    # REQUIRE_EMAIL_VERIFICATION on, login refuses until then; accounts that
    # had an email before confirmation existed were marked confirmed (0012).
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # SHA-256 of the one outstanding 6-digit code (salted with the user id):
    # the code itself only ever exists in the email.
    email_verification_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email_verification_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Wrong codes typed against the outstanding one. A million codes is a
    # small space: after a few misses the code dies and a new one is needed.
    email_verification_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # "Esqueci minha senha": the hash of the one outstanding reset link, like
    # the confirmation link above. Single use; a new request replaces it.
    password_reset_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_reset_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Plano com IA pago: vale até esta data (cada pagamento da assinatura
    # empurra para frente). No beta toda conta com e-mail já tem o plano.
    ai_plan_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Plano Essencial pago: vale até esta data, como o de cima.
    essential_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Quem paga: nome e CPF, pedidos na primeira compra e guardados para as
    # próximas (o Asaas exige os dois para cobrar). E o cliente correspondente
    # no Asaas, um por ambiente, criado uma vez.
    billing_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    billing_cpf: Mapped[str | None] = mapped_column(String(11), nullable=True)
    asaas_customer_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    asaas_sandbox_customer_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # A pessoa cancelou a renovação da assinatura (no Asaas): o plano vale até
    # o fim do período pago e não cobra de novo. Assinar de novo limpa.
    renewal_canceled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Cortesia: o plano com IA sem pagar, para quem já usava o Mnemos antes
    # dos planos. Vale até esta data; encerrar é pôr uma data.
    complimentary_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Conta de teste (marcada no admin): paga no sandbox do Asaas, e o que ela
    # gasta ou compra fica fora da receita e dos números de uso.
    payments_sandbox: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # A conta Google ligada a esta (o "sub" do Google, que não muda nem se a
    # pessoa trocar de e-mail lá). Nulo para quem só usa senha.
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    # Segredo do autenticador (TOTP) de quem é admin. Só a linha de comando do
    # servidor grava; sem ele, nem um e-mail de ADMIN_EMAILS entra no admin.
    admin_totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    admin_totp_last: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UserSyncState(Base):
    """The per-user sequence allocator behind `server_seq` (§6.2).

    A global Postgres sequence would be monotonic but not commit-ordered: a
    transaction that draws a low value and commits late is invisible to a
    device that already pulled past it — the exact hole §6.2 describes for
    timestamps. A per-user counter taken under `FOR UPDATE` serialises one
    user's pushes, which costs nothing for a single-user product and makes the
    cursor gap-free and commit-safe.
    """

    __tablename__ = "user_sync_state"

    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), primary_key=True)
    last_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class Deck(Base):
    __tablename__ = "decks"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)

    parent_id: Mapped[str | None] = mapped_column(_ID, nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Reserved and unused in v1; they exist so shared decks (§7) do not force a
    # migration. `version` gets semantics when shared decks do.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    author: Mapped[str | None] = mapped_column(String(200), nullable=True)
    license: Mapped[str | None] = mapped_column(String(100), nullable=True)
    origin: Mapped[str] = mapped_column(String(20), nullable=False, default="own")
    source_deck_id: Mapped[str | None] = mapped_column(_ID, nullable=True)

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Written by the client: it is the LWW criterion (§6.2).
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    server_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (Index("ix_decks_user_seq", "user_id", "server_seq"),)


class Card(Base):
    __tablename__ = "cards"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    deck_id: Mapped[str] = mapped_column(_ID, nullable=False)

    front: Mapped[str] = mapped_column(Text, nullable=False)
    back: Mapped[str] = mapped_column(Text, nullable=False)

    # A value of the card, not a join table (§5.1): a join table has nowhere to
    # put a tombstone, so a tag removed offline reappears on sync.
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    server_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (
        Index("ix_cards_user_seq", "user_id", "server_seq"),
        Index("ix_cards_deck", "deck_id"),
    )


class CardFlags(Base):
    """Volatile per-card state, split from `cards` on purpose (§5.1).

    Row-level LWW loses concurrent edits to different fields of one row:
    burying on the phone while fixing a typo on the tablet would discard one.
    `buried_until` also expires in 24 hours, so keeping it here stops a trivial
    daily write from competing with real text edits.
    """

    __tablename__ = "card_flags"

    card_id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    buried_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    server_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (Index("ix_card_flags_user_seq", "user_id", "server_seq"),)


class Review(Base):
    """Append-only (§5.2). No UPDATE, no DELETE — enforced by trigger."""

    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    card_id: Mapped[str] = mapped_column(_ID, nullable=False)

    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    grade: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    server_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # Written once, advisory, never authoritative (§5.2): card_state always
    # comes from replay, because a review written under different parameters
    # can disagree with another device's replay.
    interval_days_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stability_after: Mapped[float | None] = mapped_column(Float, nullable=True)
    difficulty_after: Mapped[float | None] = mapped_column(Float, nullable=True)
    scheduler_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (
        Index("ix_reviews_user_seq", "user_id", "server_seq"),
        Index("ix_reviews_card", "card_id", "reviewed_at", "id"),
        Index("ix_reviews_user_reviewed", "user_id", "reviewed_at"),
    )


class ProgressReset(Base):
    """§5.10 — resets the schedule without deleting history (§3)."""

    __tablename__ = "progress_resets"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    card_id: Mapped[str] = mapped_column(_ID, nullable=False)
    reset_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    server_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (Index("ix_progress_resets_user_seq", "user_id", "server_seq"),)


class GoalHistory(Base):
    """§9 — records the change, not a daily snapshot.

    The streak needs the goal in force on a past day; a setting only ever holds
    today's value. Append-only, so it merges by union like the review log and
    survives a reinstall.
    """

    __tablename__ = "goal_history"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    effective_from_local_date: Mapped[date] = mapped_column(Date, nullable=False)
    daily_goal: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    server_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (Index("ix_goal_history_user_seq", "user_id", "server_seq"),)


class UserSetting(Base):
    """Synced settings (§5.4).

    `desired_retention` and the FSRS vector live here because they are inputs
    to the interval formula: device-local, they make two devices compute
    different due dates from identical histories (§3.1). `daily_goal` is
    deliberately absent — it lives in goal_history.
    """

    __tablename__ = "user_settings"

    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    server_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (Index("ix_user_settings_user_seq", "user_id", "server_seq"),)


class Device(Base):
    """§8.1 — quota attaches to a device before an account exists.

    `attested` records whether App Attest / Play Integrity vouched for this
    install. With the free tier at one generation for the lifetime of the
    account (§7.7.1), a reinstall doubles everything the user was given, so
    attestation is required in v1 rather than held in reserve.
    """

    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(_ID, ForeignKey("users.id"), nullable=True)
    platform: Mapped[str] = mapped_column(String(20), nullable=False)
    attested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # iOS only: SHA256 of the attested public key, unique across devices so
    # one key cannot register two installs. Null on Android, where Play
    # Integrity has no per-device key to remember.
    attest_key_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)

    # Survives account deletion (§8.4 against §8.1). The free tier is one
    # generation for the lifetime of an *account*, and deleting the account is
    # a way to get a new one — the same attack a reinstall is, with an extra
    # step. So the device row outlives the user and keeps exactly one fact:
    # that its free allowance was already spent. No name, no email, no study
    # data; a random client-generated id and a boolean.
    free_grant_spent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TerminalCredential(Base):
    """Opaque, terminal-scoped credential used by dedicated Mnemos hardware.

    The phone/account bearer token is never copied to the terminal. Re-registering
    a terminal rotates this secret, so a lost device can be revoked independently.
    """

    __tablename__ = "terminal_credentials"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    model: Mapped[str] = mapped_column(String(80), nullable=False, default="Mnemos Terminal")
    firmware: Mapped[str] = mapped_column(String(40), nullable=False, default="unknown")
    # Desired content state chosen in the app. Empty is a valid terminal: pairing
    # never implicitly installs study content.
    deck_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # Last state reported by the physical terminal. These fields let the app
    # display desired versus actual state without treating the backend as the
    # device itself.
    reported_deck_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    card_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_cards: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    connectivity: Mapped[str | None] = mapped_column(String(24), nullable=True)
    wifi_ssid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    library_revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_terminal_credentials_user", "user_id"),)


class QuotaUsage(Base):
    """§7.7 — allowance per (user, period).

    `period_key` is `lifetime` for the free tier and `YYYY-MM` for paid plans,
    so "a period that never ends" reuses one code path instead of forking the
    reservation logic (§7.7.1).
    """

    __tablename__ = "quota_usage"

    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), primary_key=True)
    period_key: Mapped[str] = mapped_column(String(20), primary_key=True)

    used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    limit_count: Mapped[int] = mapped_column(Integer, nullable=False)


class QuotaReservation(Base):
    """An allowance claim held between enqueue and the staging of cards.

    `expires_at` exists because a worker that dies in between would otherwise
    leak the reservation forever, silently costing the user quota they never
    spent (§7.7).
    """

    __tablename__ = "quota_reservations"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    period_key: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    committed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (Index("ix_quota_reservations_user", "user_id", "committed", "expires_at"),)


class RefreshToken(Base):
    """§8.2 — stored hashed, rotated on use, with reuse detection.

    `family_id` chains every token descended from one login. Presenting an
    already-rotated token means either a leak or a blind retry; we cannot tell
    which, so the whole family is revoked.
    """

    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    family_id: Mapped[str] = mapped_column(String(64), nullable=False)

    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)

    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (Index("ix_refresh_tokens_family", "family_id"),)


class GenerationJob(Base):
    """§7.3 — one row per generation, on the queue it is also claimed from.

    The queue is this table, claimed with SELECT ... FOR UPDATE SKIP LOCKED
    (§4.2). Redis would put the quota reservation and the enqueue in two
    systems, and the failure mode of that distributed commit is charging a user
    for a job that never ran.
    """

    __tablename__ = "generation_jobs"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)

    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")

    target_deck_id: Mapped[str] = mapped_column(_ID, nullable=False)
    requested_count: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    level: Mapped[str] = mapped_column(String(20), nullable=False, default="intermediario")

    topic: Mapped[str | None] = mapped_column(Text, nullable=True)
    upload_key: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # PDF and photo: what the person wants from the material (the briefing's
    # instruction, possibly edited) and, for a PDF, the pages to read —
    # [[from, to], ...], 1-based and inclusive. Null means the whole file.
    focus: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_ranges: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # When the person saw that it failed. Until then a failed job is still owed
    # an answer: whoever left the progress screen learns about it from Hoje.
    failure_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    # The reservation this job holds, so a failure can release exactly it.
    quota_reservation_id: Mapped[str | None] = mapped_column(_ID, nullable=True)

    # §7.7 — recorded per job even though v1 enforces by count. A whiteboard
    # photo can cost ten times a topic prompt, and without the real figures
    # repricing is guesswork plus a migration.
    # Páginas de PDF ou foto lidas: entram no custo em créditos (1 a cada 10).
    pages_read: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Kept apart from tokens_in because they are not the same money: a cache
    # read bills at 0.1x and a cache write at 1.25x (§7.4). Folding them
    # together would make the recorded cost of a job wrong in both directions.
    cache_read_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        Index("ix_generation_jobs_queue", "status", "created_at"),
        Index("ix_generation_jobs_user", "user_id", "created_at"),
    )


class PendingCard(Base):
    """The approval queue (§7.8).

    `decision` is a column rather than a deletion, which buys §5.7's mandatory
    undo, the "7 de 24" counter and resume-after-abandon for free.
    """

    __tablename__ = "pending_cards"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    job_id: Mapped[str] = mapped_column(_ID, ForeignKey("generation_jobs.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    deck_id: Mapped[str] = mapped_column(_ID, nullable=False)

    front: Mapped[str] = mapped_column(Text, nullable=False)
    back: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # null | approved | discarded
    decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_pending_cards_job", "job_id", "position"),)


class AttestationChallenge(Base):
    """A single-use nonce for §8.1.

    Without one, an attestation captured once is a permanent credential:
    replaying it mints a fresh anonymous account, and with the free tier at one
    generation per lifetime that is the entire hole attestation exists to
    close. Rows are deleted when spent, so there is no state in which a
    challenge is both used and present.
    """

    __tablename__ = "attestation_challenges"

    nonce: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_id: Mapped[str] = mapped_column(_ID, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WaitlistEntry(Base):
    """Quem pediu para ser avisado: o plano com IA, o terminal quando voltar.

    Só o e-mail e o que a pessoa pediu: não é conta, não tem senha, e nada
    liga a linha a um usuário. Pedir de novo a mesma coisa não cria outra linha.
    """

    __tablename__ = "waitlist"

    email: Mapped[str] = mapped_column(String(320), primary_key=True)
    plan: Mapped[str] = mapped_column(String(20), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Invite(Base):
    """One invite code, so signups can be counted per code.

    Only the code's hash is stored, like a password: the table tells how many
    people each code brought in without being a list of working codes. The
    hint is the code's first characters, enough to tell codes apart.
    """

    __tablename__ = "invites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    code_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TerminalPairing(Base):
    """A terminal asking to join an account by showing a short code.

    The terminal starts it (no account yet), shows the code, and polls with a
    secret only it holds. Someone signed in types the code on the site to
    claim it; the terminal's next poll then registers it under that account
    and receives its own credential. No terminal token is ever stored here:
    it is minted on that poll and handed over once.
    """

    __tablename__ = "terminal_pairings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    poll_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    firmware: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claimed_by: Mapped[str | None] = mapped_column(_ID, ForeignKey("users.id"), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deck_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The terminal proved, when it asked for the code, that it holds the
    # credential it has now. Then whoever claims the code takes it over, even
    # from another account: the hardware is in their hands. Without that proof
    # (a device_id typed by someone else), another account's terminal stays put.
    takeover_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ChatUsage(Base):
    """Os tokens de cada resposta do chat, para saber quanto custa um crédito
    de chat de verdade. O id é o mesmo ``ref`` da linha do extrato."""

    __tablename__ = "chat_usage"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    model: Mapped[str] = mapped_column(String(60), nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    refused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_chat_usage_created", "created_at"),)


class AiCreditEntry(Base):
    """Uma linha do extrato da carteira de IA (app/credits/service.py).

    ``delta`` negativo é gasto, positivo é crédito comprado. ``source`` diz de
    onde saiu: ``plan`` (os créditos do mês, com ``period_key`` YYYY-MM) ou
    ``extra`` (comprados, sem validade). ``state``: ``held`` enquanto a
    geração roda, ``final`` quando cobrada, ``void`` quando desfeita.
    """

    __tablename__ = "ai_credit_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    period_key: Mapped[str] = mapped_column(String(7), nullable=False, default="")
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    ref: Mapped[str] = mapped_column(String(80), nullable=False)
    note: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    state: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_ai_credit_entries_user", "user_id", "source", "period_key"),
        Index("ix_ai_credit_entries_ref", "user_id", "ref"),
    )


class PaymentCheckout(Base):
    """Um pagamento iniciado no Mnemos e concluído na página do Asaas.

    O plano (assinatura mensal) ou um pacote de créditos. ``status`` vai de
    ``pending`` a ``paid`` quando o Asaas avisa (webhook); nada é liberado só
    porque a pessoa voltou para o site.
    """

    __tablename__ = "payment_checkouts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    product: Mapped[str] = mapped_column(String(20), nullable=False)
    value_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider_checkout_id: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    provider_customer_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    link: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # "production" ou "sandbox" (conta de teste). Fica gravado na compra: mudar
    # a conta de ambiente depois não muda onde uma compra aberta termina.
    environment: Mapped[str] = mapped_column(
        String(12), nullable=False, default="production", server_default="production"
    )
    provider_payment_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    billing_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    net_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # O cupom que deu o preço desta compra (digitado ou herdado de uma compra
    # anterior com ele, enquanto o preço promocional valer).
    coupon_code: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (Index("ix_payment_checkouts_user", "user_id", "created_at"),)


class Coupon(Base):
    """Um código de desconto criado no painel. Ver ``app.payments.coupons``."""

    __tablename__ = "coupons"

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    description: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # Preço com o cupom, em centavos, por plano: {"essencial": 990, "ia": 2990}.
    prices: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    redeem_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    months: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_redemptions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    featured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CouponRedemption(Base):
    """Uma conta que pagou com o cupom, e até quando o preço dele vale para ela."""

    __tablename__ = "coupon_redemptions"

    coupon_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("coupons.code"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), primary_key=True)
    redeemed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    benefit_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_coupon_redemptions_user", "user_id", "benefit_until"),)


class PaymentEvent(Base):
    """Avisos do Asaas já processados. Ele entrega "pelo menos uma vez": o
    mesmo evento pode chegar de novo e não pode creditar duas vezes."""

    __tablename__ = "payment_events"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    environment: Mapped[str] = mapped_column(
        String(12), nullable=False, default="production", server_default="production"
    )


class AdminSession(Base):
    """Uma entrada no admin, aberta com o código do autenticador. Só o hash
    do token fica aqui. Vale até sair (ou 30 dias sem uso)."""

    __tablename__ = "admin_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdminEvent(Base):
    """O registro de admin. Só se acrescenta: um gatilho no banco recusa
    UPDATE e DELETE. Sem chave estrangeira de propósito — apagar uma conta
    não pode apagar (nem alterar) o que um admin fez com ela."""

    __tablename__ = "admin_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_label: Mapped[str] = mapped_column(String(320), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    target_label: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    user_agent: Mapped[str] = mapped_column(String(200), nullable=False, default="")

    __table_args__ = (
        Index("ix_admin_events_at", "at"),
        Index("ix_admin_events_target", "target_id", "at"),
    )


# ---------------------------------------------------------------------------
# Provas (Enem por enquanto). Conteúdo é global (sem user_id): as questões e o
# catálogo de cursos do Sisu. O que é da pessoa — objetivo, sessões, respostas,
# estimativas — tem user_id e fica só no servidor (não entra na sincronia).
#
# Pensado para a comparação com quem tem a mesma meta, que vem depois: o
# objetivo aponta para um curso do catálogo (não texto livre), toda resposta é
# uma linha com a questão e a hora, e a estimativa é guardada por dia. Assim a
# "turma" é um GROUP BY em (curso, modalidade), sem migração nova.
# ---------------------------------------------------------------------------


class ExamQuestion(Base):
    """Uma questão objetiva. Só dois formatos: múltipla escolha e certo/errado.

    `id` é estável e legível ("enem-2023-140"): aparece no card criado a partir
    do erro e nos dados de quem respondeu.
    """

    __tablename__ = "exam_questions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    exam: Mapped[str] = mapped_column(String(20), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # "multiple_choice" | "true_false" — nunca discursiva.
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="multiple_choice")
    # "official" (da prova) | "similar" (criada a partir de oficiais, revisada).
    origin: Mapped[str] = mapped_column(String(20), nullable=False, default="official")
    based_on: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    area: Mapped[str] = mapped_column(String(20), nullable=False)
    # Só nas de língua estrangeira: "ingles" | "espanhol".
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(30), nullable=True)
    topic: Mapped[str | None] = mapped_column(String(60), nullable=True)
    formats: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    context: Mapped[str | None] = mapped_column(Text, nullable=True)
    stem: Mapped[str | None] = mapped_column(Text, nullable=True)
    # [{"letter": "A", "text": str | None, "image": str | None}]
    alternatives: Mapped[list] = mapped_column(JSONB, nullable=False)
    answer: Mapped[str] = mapped_column(String(2), nullable=False)

    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    trap: Mapped[str | None] = mapped_column(Text, nullable=True)
    card_front: Mapped[str | None] = mapped_column(Text, nullable=True)
    card_back: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Parâmetros da TRI (3PL) dos microdados do Inep, quando importados. Sem
    # eles a nota é uma estimativa pelo acerto; com eles, pela TRI.
    irt_a: Mapped[float | None] = mapped_column(Float, nullable=True)
    irt_b: Mapped[float | None] = mapped_column(Float, nullable=True)
    irt_c: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Anulada pelo Inep, quebrada na importação ou reprovada na revisão: fica
    # no banco (respostas antigas apontam para ela) mas não é sorteada.
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    classified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_exam_questions_pick", "exam", "area", "subject", "topic"),
        Index("ix_exam_questions_year", "exam", "year", "number"),
    )


class SisuCourse(Base):
    """Um curso no Sisu, com pesos e notas de corte da última edição importada.

    `id` é nosso e estável entre edições (sigla, campus, curso, grau, turno);
    `sisu_code` é o código da oferta, que o MEC troca a cada edição.
    """

    __tablename__ = "sisu_courses"

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    sisu_year: Mapped[int] = mapped_column(Integer, nullable=False)
    sisu_code: Mapped[str] = mapped_column(String(20), nullable=False)
    institution: Mapped[str] = mapped_column(String(200), nullable=False)
    institution_short: Mapped[str] = mapped_column(String(40), nullable=False)
    campus: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(2), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    degree: Mapped[str] = mapped_column(String(40), nullable=False)
    shift: Mapped[str] = mapped_column(String(40), nullable=False)
    seats: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # {"natureza": 1.0, "humanas": 1.0, "linguagens": 1.0, "matematica": 1.0, "redacao": 1.0}
    weights: Mapped[dict] = mapped_column(JSONB, nullable=False)
    minimums: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # {"ampla": 730.74, "cotas": 650.1} — "cotas" é a menor entre as cotas da
    # Lei 12.711; a lista completa fica em `cutoffs_detail`.
    cutoffs: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    cutoffs_detail: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Sem acento e em minúsculas, para a busca por palavras.
    search: Mapped[str] = mapped_column(Text, nullable=False)
    # "sisu" | "vestibular" (prova própria da instituição, como o PSUM da Unit).
    # Num vestibular próprio os pesos são os da 1ª fase objetiva e não há nota
    # de corte na escala do Enem.
    admission: Mapped[str] = mapped_column(String(20), nullable=False, default="sisu")
    admission_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A prova própria do curso, quando há questões dela no banco ("psum").
    # O objetivo passa a usar essa prova e completa com o Enem.
    exam: Mapped[str | None] = mapped_column(String(20), nullable=True)

    __table_args__ = (Index("ix_sisu_courses_state", "state", "institution_short"),)


class StudyGoal(Base):
    """O objetivo de alguém: prova, curso e rotina.

    Uma pessoa pode ter mais de um no futuro (a tabela não impede); hoje o app
    usa o mais recente não arquivado.
    """

    __tablename__ = "study_goals"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    exam: Mapped[str] = mapped_column(String(20), nullable=False, default="enem")
    course_id: Mapped[str | None] = mapped_column(
        String(160), ForeignKey("sisu_courses.id"), nullable=True
    )
    second_course_id: Mapped[str | None] = mapped_column(
        String(160), ForeignKey("sisu_courses.id"), nullable=True
    )
    # "ampla" | "cotas"
    modality: Mapped[str] = mapped_column(String(10), nullable=False, default="ampla")
    exam_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    hours_per_week: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=6)
    # Segunda = 0 … domingo = 6.
    days: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="ingles")
    prior_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # "diagnostic" | "self" | "basic"
    start_mode: Mapped[str] = mapped_column(String(12), nullable=False, default="diagnostic")
    # {"matematica": "fraco" | "ok" | "forte", ...} quando start_mode = "self".
    self_levels: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    essay_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    # {"fisica": 1.4, ...}: multiplica o peso sugerido de cada matéria.
    weight_overrides: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    errors_to_cards: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reminder: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    errors_deck_id: Mapped[str | None] = mapped_column(_ID, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_study_goals_user", "user_id", "created_at"),
        # A turma de quem tem a mesma meta (comparação, depois).
        Index("ix_study_goals_cohort", "exam", "course_id", "modality"),
    )


class StudySession(Base):
    """Questões escolhidas de uma vez (a sessão do dia, o diagnóstico, um
    treino de assunto). A ordem é a de `question_ids`."""

    __tablename__ = "study_sessions"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    goal_id: Mapped[str] = mapped_column(_ID, ForeignKey("study_goals.id"), nullable=False)
    # "daily" | "diagnostic" | "topic" | "retry"
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    topic: Mapped[str | None] = mapped_column(String(60), nullable=True)
    question_ids: Mapped[list] = mapped_column(JSONB, nullable=False)
    # Por que cada questão entrou: {"enem-2023-140": "retry" | "plan" | ...}
    reasons: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estimate_before: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (Index("ix_study_sessions_user_day", "user_id", "day"),)


class QuestionAttempt(Base):
    """Uma resposta. Só se acrescenta: é o dado bruto de tudo — desempenho,
    plano, estimativa e, depois, a comparação entre pessoas e a dificuldade
    real de cada questão."""

    __tablename__ = "question_attempts"

    id: Mapped[str] = mapped_column(_ID, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    goal_id: Mapped[str] = mapped_column(_ID, ForeignKey("study_goals.id"), nullable=False)
    session_id: Mapped[str | None] = mapped_column(
        _ID, ForeignKey("study_sessions.id"), nullable=True
    )
    question_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("exam_questions.id"), nullable=False
    )
    # A letra marcada; "C"/"E" no certo/errado; null = em branco.
    choice: Mapped[str | None] = mapped_column(String(2), nullable=True)
    correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    card_id: Mapped[str | None] = mapped_column(_ID, nullable=True)

    __table_args__ = (
        Index("ix_question_attempts_user", "user_id", "answered_at"),
        Index("ix_question_attempts_question", "question_id", "answered_at"),
        Index("ix_question_attempts_session", "session_id"),
    )


class GoalEstimate(Base):
    """A nota estimada de um objetivo, uma linha por dia (a última do dia
    vale). Guarda a série do gráfico e é a base da comparação na turma."""

    __tablename__ = "goal_estimates"

    goal_id: Mapped[str] = mapped_column(_ID, ForeignKey("study_goals.id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    user_id: Mapped[str] = mapped_column(_ID, ForeignKey("users.id"), nullable=False)
    # {"matematica": 712.0, ...}; áreas sem respostas suficientes ficam de fora.
    areas: Mapped[dict] = mapped_column(JSONB, nullable=False)
    weighted: Mapped[float | None] = mapped_column(Float, nullable=True)
    answered: Mapped[int] = mapped_column(Integer, nullable=False)
    # "accuracy" (pelo acerto) | "irt" (pela TRI, quando houver parâmetros).
    method: Mapped[str] = mapped_column(String(12), nullable=False, default="accuracy")
