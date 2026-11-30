"""Respostas do admin. Rotas fora do OpenAPI público, mas tipadas igual."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class AdminMe(BaseModel):
    email: str


class AdminSessionOpened(BaseModel):
    token: str
    email: str


class Ok(BaseModel):
    ok: bool = True


class CodeBody(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class AuditLine(BaseModel):
    at: datetime
    action: str
    actor: str
    target: str
    detail: str
    ip: str
    user_agent: str


class PaymentLine(BaseModel):
    id: str
    at: datetime
    user_id: str
    email: str
    product: str
    label: str
    method: str | None
    status: str
    environment: str
    value_cents: int
    net_cents: int | None
    credits: int
    paid_at: datetime | None
    refunded_at: datetime | None
    provider_ref: str | None


class Kpi(BaseModel):
    label: str
    value: str
    note: str


class DayCount(BaseModel):
    day: date
    count: int


class SpendLine(BaseModel):
    label: str
    credits: int


class InviteSummary(BaseModel):
    id: str
    label: str
    hint: str
    people: int
    active: int
    paying: int
    credits: int
    max_uses: int | None
    created_at: datetime | None
    revoked: bool


class Overview(BaseModel):
    days: int
    kpis: list[Kpi]
    daily_active: list[DayCount]
    spend: list[SpendLine]
    tokens_in: int
    tokens_out: int
    invites: list[InviteSummary]
    payments: list[PaymentLine]
    revenue_net_cents: int
    audit: list[AuditLine]


class AccountRow(BaseModel):
    id: str
    email: str
    invite: str
    plan: str
    credits_used: int
    credits_total: int
    reviews_7d: int
    last_active: datetime | None
    test: bool
    created_at: datetime


class AccountList(BaseModel):
    rows: list[AccountRow]
    counts: dict[str, int]


class CreditLine(BaseModel):
    at: datetime
    kind: str
    note: str
    amount: int


class AccountDetail(BaseModel):
    id: str
    email: str
    created_at: datetime
    invite: str
    plan: str
    test: bool
    reviews_30d: int
    days_studied_30d: int
    cards: int
    decks: int
    sources: dict[str, int]
    plan_left: int
    plan_total: int
    extra_left: int
    credits_history: list[CreditLine]
    payments: list[PaymentLine]
    audit: list[AuditLine]


class TestModeBody(BaseModel):
    enabled: bool
    email: str
    reason: str = Field(min_length=3, max_length=300)
    code: str = Field(min_length=6, max_length=8)


class CreditsBody(BaseModel):
    amount: int = Field(ge=1, le=1000)
    reason: str = Field(min_length=3, max_length=300)
    code: str = Field(min_length=6, max_length=8)


class MixLine(BaseModel):
    product: str
    label: str
    count: int
    net_cents: int


class Subscription(BaseModel):
    user_id: str
    email: str
    product: str
    since: datetime | None
    until: datetime | None
    active: bool


class PaymentsPage(BaseModel):
    environment: str
    revenue_net_cents: int
    revenue_gross_cents: int
    subscribers: int
    one_month: int
    packs_sold: int
    pack_credits: int
    pending_count: int
    pending_cents: int
    refunds_count: int
    refunds_cents: int
    mix: list[MixLine]
    webhooks_month: int
    webhook_last: datetime | None
    webhook_queue: str
    rows: list[PaymentLine]
    subscriptions: list[Subscription]


class InviteList(BaseModel):
    invites: list[InviteSummary]


class InviteCreateBody(BaseModel):
    label: str = Field(min_length=2, max_length=120)
    max_uses: int | None = Field(default=None, ge=1, le=100000)
    code: str = Field(min_length=6, max_length=8)


class InviteCreated(BaseModel):
    invite: InviteSummary
    invite_code: str


class InvitePerson(BaseModel):
    id: str
    email: str
    joined: datetime
    last_active: datetime | None
    test: bool


class InvitePeople(BaseModel):
    people: list[InvitePerson]


class AuditPage(BaseModel):
    lines: list[AuditLine]
    counts: dict[str, int]
    denied_24h: int


class CouponSummary(BaseModel):
    coupon: str  # o código que a pessoa digita
    description: str
    essencial_cents: int | None
    ia_cents: int | None
    essencial_list_cents: int
    ia_list_cents: int
    redeem_until: datetime
    months: int
    max_redemptions: int | None
    used: int
    featured: bool
    active: bool
    expired: bool
    created_at: datetime


class CouponList(BaseModel):
    coupons: list[CouponSummary]


class CouponCreateBody(BaseModel):
    coupon: str = Field(min_length=3, max_length=40)
    description: str = Field(default="", max_length=200)
    essencial_cents: int | None = Field(default=None, ge=100, le=100000)
    ia_cents: int | None = Field(default=None, ge=100, le=100000)
    # Último dia em que o código pode ser usado (inclusive, horário de Brasília).
    redeem_until: date
    months: int = Field(default=1, ge=1, le=24)
    max_redemptions: int | None = Field(default=None, ge=1, le=100000)
    featured: bool = False
    code: str = Field(min_length=6, max_length=8)


class CouponUpdateBody(BaseModel):
    active: bool | None = None
    featured: bool | None = None
    code: str = Field(min_length=6, max_length=8)
