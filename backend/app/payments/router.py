"""Comprar o plano com IA ou créditos avulsos. Regras em ``service.py``."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.deps import CurrentUser, DbSession
from app.models import User
from app.payments import coupons, service

router = APIRouter(prefix="/v1/payments", tags=["payments"])
log = logging.getLogger("app.payments")


class CheckoutRequest(BaseModel):
    product: Literal["plan", "plan_month", "essential", "essential_month", "pack_150", "pack_400"]
    coupon: str | None = Field(default=None, max_length=40)


class ProfileBody(BaseModel):
    name: str = Field(min_length=3, max_length=160)
    cpf: str = Field(min_length=11, max_length=14)


class ProfileResponse(BaseModel):
    ready: bool
    name: str | None = None
    cpf: str | None = None  # mascarado


class PixRequest(BaseModel):
    product: Literal["plan_month", "essential_month", "pack_150", "pack_400"]
    coupon: str | None = Field(default=None, max_length=40)


class CouponPlan(BaseModel):
    tier: str  # "essencial" | "ia"
    label: str
    list_price_cents: int
    price_cents: int


class CouponResponse(BaseModel):
    code: str
    description: str
    months: int
    redeem_until: datetime
    plans: list[CouponPlan]


def _coupon_response(coupon) -> CouponResponse:
    return CouponResponse(
        code=coupon.code,
        description=coupon.description,
        months=coupon.months,
        redeem_until=coupon.redeem_until,
        plans=[CouponPlan(**plan) for plan in coupons.plan_prices(coupon)],
    )


def _coupon_refused(exc: coupons.CouponError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.reason)


class PixResponse(BaseModel):
    id: str
    qr_png: str
    payload: str
    expires_at: str | None = None
    value_cents: int


class CheckoutResponse(BaseModel):
    id: str
    link: str


class CheckoutStatusResponse(BaseModel):
    id: str
    product: str
    status: str
    credits: int
    paid_at: datetime | None = None


class WebhookResponse(BaseModel):
    received: bool = True


@router.post(
    "/checkout",
    operation_id="startCheckout",
    response_model=CheckoutResponse,
    summary="Start paying for the AI plan or a credit pack",
)
def start_checkout(
    body: CheckoutRequest, user_id: CurrentUser, session: DbSession
) -> CheckoutResponse:
    try:
        row = service.start_checkout(session, user_id, body.product, coupon=body.coupon)
    except coupons.CouponError as exc:
        raise _coupon_refused(exc) from exc
    except service.PlanRequiredForPacks as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "plan_required_for_packs") from exc
    except service.PaymentsUnavailable as exc:
        session.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "payments_unavailable") from exc
    session.commit()
    return CheckoutResponse(id=row.id, link=row.link or "")


@router.get(
    "/coupon/{code}",
    operation_id="checkCoupon",
    response_model=CouponResponse,
    summary="Whether a coupon code can be used now, and the prices it gives",
)
def check_coupon(code: str, user_id: CurrentUser, session: DbSession) -> CouponResponse:
    try:
        coupon = coupons.usable(session, code, datetime.now(UTC))
    except coupons.CouponError as exc:
        raise _coupon_refused(exc) from exc
    return _coupon_response(coupon)


@router.get(
    "/promo",
    operation_id="getPromo",
    response_model=CouponResponse | None,
    summary="The promotion shown on the site, if one is running (no sign-in)",
)
def get_promo(session: DbSession) -> CouponResponse | None:
    coupon = coupons.featured(session, datetime.now(UTC))
    return _coupon_response(coupon) if coupon is not None else None


@router.get(
    "/profile",
    operation_id="getPaymentProfile",
    response_model=ProfileResponse,
    summary="Name and CPF of who pays (asked once)",
)
def get_profile(user_id: CurrentUser, session: DbSession) -> ProfileResponse:
    user = session.get(User, user_id)
    ready = bool(user and user.billing_name and user.billing_cpf)
    return ProfileResponse(
        ready=ready,
        name=user.billing_name if user else None,
        cpf=service.masked_cpf(user.billing_cpf) if user else None,
    )


@router.put(
    "/profile",
    operation_id="savePaymentProfile",
    response_model=ProfileResponse,
    summary="Save name and CPF for this and the next purchases",
)
def save_profile(body: ProfileBody, user_id: CurrentUser, session: DbSession) -> ProfileResponse:
    try:
        service.save_profile(session, user_id, body.name, body.cpf)
    except service.InvalidProfile as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_profile") from exc
    session.commit()
    return get_profile(user_id, session)


@router.post(
    "/pix",
    operation_id="startPix",
    response_model=PixResponse,
    summary="A Pix charge shown inside Mnemos (QR and copy-and-paste code)",
)
def start_pix(body: PixRequest, user_id: CurrentUser, session: DbSession) -> PixResponse:
    try:
        charge = service.start_pix(session, user_id, body.product, coupon=body.coupon)
    except coupons.CouponError as exc:
        raise _coupon_refused(exc) from exc
    except service.ProfileRequired as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "profile_required") from exc
    except service.PlanRequiredForPacks as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "plan_required_for_packs") from exc
    except (service.PaymentsUnavailable, service.UnknownProduct) as exc:
        session.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "payments_unavailable") from exc
    session.commit()
    return PixResponse(
        id=charge.row.id,
        qr_png=charge.qr_png,
        payload=charge.payload,
        expires_at=charge.expires_at,
        value_cents=charge.row.value_cents,
    )


@router.get(
    "/checkout/{checkout_id}",
    operation_id="getCheckout",
    response_model=CheckoutStatusResponse,
    summary="Whether a checkout was paid yet",
)
def get_checkout(
    checkout_id: str, user_id: CurrentUser, session: DbSession
) -> CheckoutStatusResponse:
    row = service.checkout_status(session, user_id, checkout_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "checkout_not_found")
    return CheckoutStatusResponse(
        id=row.id, product=row.product, status=row.status, credits=row.credits, paid_at=row.paid_at
    )


async def _receive(request: Request, session, token: str | None, environment: str):
    if not service.token_valid(token, environment):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_webhook_token")
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_json") from exc
    payload = payload if isinstance(payload, dict) else {}
    outcome = service.handle_event(session, payload, environment=environment)
    session.commit()
    log.info("asaas %s webhook %s: %s", environment, payload.get("event"), outcome)
    return WebhookResponse()


class CancelResponse(BaseModel):
    plan_until: datetime | None = None


@router.post(
    "/subscription/cancel",
    operation_id="cancelSubscription",
    response_model=CancelResponse,
    summary="Stop renewing the subscription (the plan lasts until the paid period ends)",
)
def cancel_subscription(user_id: CurrentUser, session: DbSession) -> CancelResponse:
    try:
        until = service.cancel_renewal(session, user_id)
    except service.NoSubscription as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no_subscription") from exc
    except service.PaymentsUnavailable as exc:
        session.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "payments_unavailable") from exc
    session.commit()
    return CancelResponse(plan_until=until)


@router.post(
    "/asaas/webhook",
    operation_id="asaasWebhook",
    response_model=WebhookResponse,
    summary="Payment notices from Asaas",
)
async def asaas_webhook(
    request: Request,
    session: DbSession,
    asaas_access_token: str | None = Header(default=None),
) -> WebhookResponse:
    """Recusa avisos sem o token combinado. Responde 200 a tudo que entende
    (e ao que ignora): um erro faria o Asaas reenviar e, depois de várias
    falhas, pausar a fila de avisos."""
    return await _receive(request, session, asaas_access_token, service.PRODUCTION)


@router.post(
    "/asaas/sandbox/webhook",
    operation_id="asaasSandboxWebhook",
    response_model=WebhookResponse,
    summary="Payment notices from the Asaas sandbox (test accounts)",
)
async def asaas_sandbox_webhook(
    request: Request,
    session: DbSession,
    asaas_access_token: str | None = Header(default=None),
) -> WebhookResponse:
    """O mesmo, para as contas de teste. Outra URL e outro token: um aviso do
    sandbox nunca é lido como pagamento de verdade."""
    return await _receive(request, session, asaas_access_token, service.SANDBOX)
