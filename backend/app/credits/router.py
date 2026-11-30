"""A carteira de IA vista pelo cliente: saldo, preços, pacotes e extrato."""

from __future__ import annotations

from datetime import UTC, date, datetime

from fastapi import APIRouter
from pydantic import BaseModel

from app.credits import service
from app.deps import CurrentUser, DbSession
from app.models import User
from app.payments import coupons
from app.payments import service as payments
from app.payments.products import PRODUCTS

router = APIRouter(prefix="/v1/credits", tags=["credits"])


class CreditCosts(BaseModel):
    per_card: int = 1
    per_page: int = service.CREDITS_PER_PAGE
    per_question: int = service.CHAT_COST


class CreditPack(BaseModel):
    product: str
    credits: int
    price_cents: int
    label: str


class CreditLine(BaseModel):
    at: datetime
    note: str
    kind: str
    amount: int
    pending: bool


class PlanOffer(BaseModel):
    tier: str  # "essencial" | "ia"
    label: str
    price_cents: int
    monthly_credits: int
    subscription: str  # produto da assinatura (cartão)
    one_month: str  # produto do mês avulso (Pix ou cartão)
    # O preço para esta conta, quando um cupom que ela usou ainda vale.
    your_price_cents: int | None = None


class CouponBenefit(BaseModel):
    code: str
    until: datetime


class WalletResponse(BaseModel):
    # "gratis", "essencial" ou "ia". O grátis tem limite de baralhos.
    tier: str = "gratis"
    deck_limit: int | None = None
    complimentary_until: datetime | None = None
    essential_until: datetime | None = None
    plans: list[PlanOffer] = []
    # Assinatura no cartão: qual plano, se ainda renova e até quando vale.
    subscription_product: str | None = None
    subscription_renews: bool = False
    renewal_canceled_at: datetime | None = None
    has_plan: bool
    plan_total: int
    plan_used: int
    plan_left: int
    extra_left: int
    total_left: int
    renews_on: date
    plan_until: datetime | None = None
    costs: CreditCosts = CreditCosts()
    packs: list[CreditPack]
    plan_price_cents: int
    pix: bool
    coupon: CouponBenefit | None = None
    history: list[CreditLine]


@router.get(
    "",
    operation_id="getCreditWallet",
    response_model=WalletResponse,
    summary="The AI credit wallet: balance, prices and recent activity",
)
def get_wallet(user_id: CurrentUser, session: DbSession) -> WalletResponse:
    w = service.wallet(session, user_id)
    # As duas linhas de um mesmo uso (plano + comprados) viram uma no extrato.
    grouped: dict[str, CreditLine] = {}
    for entry in service.history(session, user_id, limit=80):
        key = f"{entry.kind}:{entry.ref}"
        line = grouped.get(key)
        if line is None:
            grouped[key] = CreditLine(
                at=entry.created_at,
                note=entry.note,
                kind=entry.kind,
                amount=entry.delta,
                pending=entry.state == "held",
            )
        else:
            line.amount += entry.delta

    user = session.get(User, user_id)
    sub = payments.current_subscription(session, user_id)
    if sub is not None and user is not None:
        field = "ai_plan_until" if sub.product == "plan" else "essential_until"
        until = getattr(user, field)
        if not until or until <= datetime.now(UTC):
            sub = None  # assinatura antiga, já vencida
    found = coupons.benefit(session, user_id, datetime.now(UTC))
    promo = (found[0].prices or {}) if found else {}
    return WalletResponse(
        coupon=CouponBenefit(code=found[0].code, until=found[1].benefit_until) if found else None,
        has_plan=w.has_plan,
        plan_total=w.plan_total,
        plan_used=w.plan_used,
        plan_left=w.plan_left,
        extra_left=w.extra_left,
        total_left=w.total_left,
        renews_on=w.renews_on,
        plan_until=user.ai_plan_until if user else None,
        tier=w.tier,
        subscription_product=sub.product if sub else None,
        subscription_renews=bool(sub and user and user.renewal_canceled_at is None),
        renewal_canceled_at=user.renewal_canceled_at if user else None,
        deck_limit=service.FREE_DECK_LIMIT if w.tier == service.FREE else None,
        complimentary_until=user.complimentary_until if user else None,
        essential_until=user.essential_until if user else None,
        plans=[
            PlanOffer(
                tier=service.ESSENTIAL,
                label="Essencial",
                price_cents=PRODUCTS["essential"].price_cents,
                monthly_credits=service.ESSENTIAL_MONTHLY,
                subscription="essential",
                one_month="essential_month",
                your_price_cents=promo.get(service.ESSENTIAL),
            ),
            PlanOffer(
                tier=service.IA,
                label="Com IA",
                price_cents=PRODUCTS["plan"].price_cents,
                monthly_credits=service.PLAN_MONTHLY,
                subscription="plan",
                one_month="plan_month",
                your_price_cents=promo.get(service.IA),
            ),
        ],
        packs=[
            CreditPack(product=p.key, credits=p.credits, price_cents=p.price_cents, label=p.label)
            for p in PRODUCTS.values()
            if p.credits and p.for_sale
        ],
        plan_price_cents=PRODUCTS["plan"].price_cents,
        pix=payments.pix_enabled(payments.environment_for(user)),
        history=list(grouped.values())[:40],
    )
