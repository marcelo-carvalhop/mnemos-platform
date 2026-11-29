"""Pagamentos pelo Asaas: Checkout hospedado e avisos (webhooks).

O Mnemos nunca vê cartão nem CPF: cria um Checkout no Asaas, manda a pessoa
para o link dele (Pix ou cartão) e só libera o que foi comprado quando o
Asaas avisa que o pagamento entrou. Voltar para o site pela URL de sucesso
não libera nada — qualquer um poderia abrir essa URL.

Avisos chegam "pelo menos uma vez": cada um é registrado pelo ``id`` e um
repetido é ignorado. Créditos comprados são creditados pelo id do checkout,
então nem dois avisos diferentes do mesmo pagamento somam duas vezes.
"""

from __future__ import annotations

import base64
import hmac
import logging
import secrets
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.credits import service as credits
from app.models import PaymentCheckout, PaymentEvent, User
from app.payments.products import IA, PRODUCTS, SUBSCRIPTIONS, Product

log = logging.getLogger("app.payments")

# Um mês pago empurra o plano para 32 dias depois do pagamento: um dia de
# folga para a cobrança seguinte cair sem a IA pausar no meio.
PLAN_PERIOD = timedelta(days=32)
_ITEM_IMAGE = base64.b64encode((Path(__file__).parent / "item.png").read_bytes()).decode()


class PaymentsUnavailable(Exception):
    """Sem chave configurada, ou o Asaas recusou/não respondeu."""


class UnknownProduct(Exception):
    pass


class PlanRequiredForPacks(Exception):
    """Pacotes de créditos são para quem já assina um plano."""


PRODUCTION = "production"
SANDBOX = "sandbox"


def environment_for(user: User | None) -> str:
    """Conta de teste paga no sandbox; todo o resto, em produção."""
    return SANDBOX if user is not None and user.payments_sandbox else PRODUCTION


def pix_enabled(environment: str) -> bool:
    settings = get_settings()
    return settings.asaas_sandbox_pix if environment == SANDBOX else settings.asaas_pix


def _client(environment: str = PRODUCTION) -> httpx.Client:
    settings = get_settings()
    if environment == SANDBOX:
        key, base = settings.asaas_sandbox_api_key, settings.asaas_sandbox_base_url
    else:
        key, base = settings.asaas_api_key, settings.asaas_base_url
    if not key:
        raise PaymentsUnavailable(f"no Asaas key for {environment}")
    return httpx.Client(
        base_url=base.rstrip("/"),
        headers={
            "access_token": key,
            "Content-Type": "application/json",
            "User-Agent": "Mnemos",
        },
        timeout=20,
    )


def start_checkout(
    session: Session, user_id: str, product_key: str, *, now: datetime | None = None
) -> PaymentCheckout:
    """Cria o Checkout no Asaas e devolve a linha com o link para pagar."""
    now = now or datetime.now(UTC)
    product = PRODUCTS.get(product_key)
    if product is None:
        raise UnknownProduct(product_key)
    user = session.get(User, user_id)
    if user is None or not user.email:
        raise PaymentsUnavailable("account without email")

    if product.credits and credits.tier_of(user, now) == credits.FREE:
        raise PlanRequiredForPacks(product.key)
    environment = environment_for(user)
    row = PaymentCheckout(
        id=secrets.token_hex(18),
        user_id=user_id,
        product=product.key,
        value_cents=product.price_cents,
        credits=product.credits,
        status="pending",
        created_at=now,
        environment=environment,
    )
    body = _checkout_body(product, row.id, user.email, now, environment)
    try:
        with _client(environment) as client:
            response = client.post("/checkouts", json=body)
    except httpx.HTTPError as exc:
        raise PaymentsUnavailable(f"asaas unreachable: {exc}") from exc
    if response.status_code != 200:
        log.warning("asaas checkout refused: %s %s", response.status_code, response.text[:500])
        raise PaymentsUnavailable(f"asaas refused: {response.status_code}")
    data = response.json()
    row.provider_checkout_id = data.get("id")
    row.link = data.get("link")
    session.add(row)
    session.flush()
    return row


def _checkout_body(
    product: Product, checkout_id: str, email: str, now: datetime, environment: str = PRODUCTION
) -> dict:
    base = get_settings().public_web_url.rstrip("/")
    back = f"{base}/carteira?pagamento={checkout_id}"
    body: dict = {
        # Recorrente só no cartão (regra do Asaas); avulso aceita Pix.
        "billingTypes": (
            ["PIX", "CREDIT_CARD"]
            if pix_enabled(environment) and not product.recurring
            else ["CREDIT_CARD"]
        ),
        "chargeTypes": ["RECURRENT" if product.recurring else "DETACHED"],
        "minutesToExpire": 60,
        "externalReference": checkout_id,
        "callback": {
            "successUrl": back,
            "cancelUrl": f"{base}/carteira",
            "expiredUrl": f"{base}/carteira",
        },
        "items": [
            {
                "name": product.label[:30],
                "description": _description(product),
                "quantity": 1,
                "value": product.price_cents / 100,
                "imageBase64": _ITEM_IMAGE,
            }
        ],
        # Sem customerData: dado parcial obriga a mandar todos (nome, CPF,
        # endereço). Assim a própria página do Asaas pede o que precisar.
    }
    if product.recurring:
        body["subscription"] = {
            "cycle": "MONTHLY",
            "nextDueDate": date.fromtimestamp(now.timestamp()).isoformat(),
        }
    return body


def _description(product: Product) -> str:
    if product.plan == IA:
        what = f"{credits.PLAN_MONTHLY} créditos de IA por mês no Mnemos"
    elif product.plan:
        what = f"Baralhos ilimitados e {credits.ESSENTIAL_MONTHLY} créditos de IA por mês"
    else:
        return f"{product.credits} créditos de IA no Mnemos, sem validade"
    return what if product.recurring else f"Um mês: {what}"


def token_valid(received: str | None, environment: str = PRODUCTION) -> bool:
    settings = get_settings()
    expected = (
        settings.asaas_sandbox_webhook_token
        if environment == SANDBOX
        else settings.asaas_webhook_token
    )
    if not expected or not received:
        return False
    return hmac.compare_digest(received.encode(), expected.encode())


def handle_event(
    session: Session,
    payload: dict,
    *,
    environment: str = PRODUCTION,
    now: datetime | None = None,
) -> str:
    """Processa um aviso do Asaas. Devolve o que fez (para o log)."""
    now = now or datetime.now(UTC)
    event_id = str(payload.get("id") or "")
    event = str(payload.get("event") or "")
    if not event_id:
        return "ignored: no id"
    key = event_id if environment == PRODUCTION else f"{SANDBOX}:{event_id}"
    try:
        with session.begin_nested():
            session.add(
                PaymentEvent(
                    id=key[:120], event=event[:40], received_at=now, environment=environment
                )
            )
            session.flush()
    except IntegrityError:
        return "duplicate"

    if event == "CHECKOUT_PAID":
        return _checkout_paid(session, payload.get("checkout") or {}, environment, now)
    if event in ("PAYMENT_CONFIRMED", "PAYMENT_RECEIVED"):
        return _payment_received(session, payload.get("payment") or {}, environment, now)
    if event == "PAYMENT_REFUNDED":
        return _payment_refunded(session, payload.get("payment") or {}, environment, now)
    if event in ("CHECKOUT_CANCELED", "CHECKOUT_EXPIRED"):
        row = _by_checkout(session, (payload.get("checkout") or {}).get("id"), environment)
        if row is not None and row.status == "pending":
            row.status = "canceled" if event == "CHECKOUT_CANCELED" else "expired"
            session.flush()
        return f"checkout {event.lower()}"
    return f"ignored: {event}"


def _by_checkout(
    session: Session, provider_id: str | None, environment: str
) -> PaymentCheckout | None:
    if not provider_id:
        return None
    return session.execute(
        select(PaymentCheckout).where(
            PaymentCheckout.provider_checkout_id == str(provider_id),
            PaymentCheckout.environment == environment,
        )
    ).scalar_one_or_none()


def _by_payment(session: Session, payment: dict, environment: str) -> PaymentCheckout | None:
    """A compra de um pagamento: pelo checkout de onde ele saiu, ou pelo id
    do pagamento já ligado antes."""
    row = _by_checkout(session, payment.get("checkoutSession"), environment)
    if row is None and payment.get("id"):
        row = session.execute(
            select(PaymentCheckout).where(
                PaymentCheckout.provider_payment_id == str(payment["id"]),
                PaymentCheckout.environment == environment,
            )
        ).scalar_one_or_none()
    return row


def _cents(value) -> int | None:
    try:
        return round(float(value) * 100)
    except (TypeError, ValueError):
        return None


def _link_payment(row: PaymentCheckout, payment: dict) -> None:
    if payment.get("id") and not row.provider_payment_id:
        row.provider_payment_id = str(payment["id"])[:80]
    if payment.get("billingType"):
        row.billing_type = str(payment["billingType"])[:20]
    net = _cents(payment.get("netValue"))
    if net is not None:
        row.net_cents = net


def _mark_paid(session: Session, row: PaymentCheckout, now: datetime) -> None:
    if row.status != "paid":
        row.status = "paid"
        row.paid_at = row.paid_at or now
    product = PRODUCTS.get(row.product)
    if product and product.recurring and row.provider_checkout_id:
        # Uma assinatura nova (não a renovação de uma antiga): volta a renovar.
        user = session.get(User, row.user_id)
        if user is not None:
            user.renewal_canceled_at = None
    if product and product.credits:
        credits.grant_extra(
            session, row.user_id, product.credits, ref=row.id, note=product.label, at=now
        )
    elif product and product.plan:
        _extend_plan(session, row.user_id, now, product.plan)


def _checkout_paid(session: Session, checkout: dict, environment: str, now: datetime) -> str:
    row = _by_checkout(session, checkout.get("id"), environment)
    if row is None:
        return "unknown checkout"
    if row.status == "refunded":
        return "already refunded"
    customer = checkout.get("customer")
    if isinstance(customer, dict):
        customer = customer.get("id")
    if customer and not row.provider_customer_id:
        row.provider_customer_id = str(customer)
    _mark_paid(session, row, now)
    session.flush()
    return f"paid {row.product}"


def _payment_received(session: Session, payment: dict, environment: str, now: datetime) -> str:
    """Liga o pagamento à compra (forma, líquido) e renova a assinatura.

    As cobranças dos meses seguintes da assinatura não têm checkout: cada uma
    vira uma linha própria, para a receita contar todos os meses.
    """
    row = _by_payment(session, payment, environment)
    customer = payment.get("customer")
    if row is None and payment.get("subscription") and customer:
        # A primeira cobrança da assinatura é a do próprio checkout.
        first = session.execute(
            select(PaymentCheckout)
            .where(
                PaymentCheckout.provider_customer_id == str(customer),
                PaymentCheckout.product.in_(SUBSCRIPTIONS),
                PaymentCheckout.environment == environment,
                PaymentCheckout.provider_payment_id.is_(None),
                PaymentCheckout.provider_checkout_id.is_not(None),
            )
            .order_by(PaymentCheckout.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if first is not None and first.created_at > now - timedelta(days=3):
            row = first
    if row is not None:
        _link_payment(row, payment)
        if row.status == "pending":
            _mark_paid(session, row, now)
        elif row.product in SUBSCRIPTIONS and row.status == "paid":
            _extend_plan(session, row.user_id, now, PRODUCTS[row.product].plan)
        session.flush()
        return f"payment linked to {row.product}"

    if not payment.get("subscription") or not customer:
        return "ignored: payment without a known purchase"
    plan = session.execute(
        select(PaymentCheckout)
        .where(
            PaymentCheckout.provider_customer_id == str(customer),
            PaymentCheckout.product.in_(SUBSCRIPTIONS),
            PaymentCheckout.environment == environment,
        )
        .order_by(PaymentCheckout.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if plan is None:
        return "subscription payment for unknown customer"
    renewal = PaymentCheckout(
        id=secrets.token_hex(18),
        user_id=plan.user_id,
        product=plan.product,
        value_cents=_cents(payment.get("value")) or plan.value_cents,
        credits=0,
        provider_customer_id=plan.provider_customer_id,
        status="paid",
        created_at=now,
        paid_at=now,
        environment=environment,
    )
    _link_payment(renewal, payment)
    session.add(renewal)
    _extend_plan(session, plan.user_id, now, PRODUCTS[plan.product].plan)
    session.flush()
    return "plan renewed"


def _payment_refunded(session: Session, payment: dict, environment: str, now: datetime) -> str:
    """Reembolso feito no painel do Asaas: tira o que a compra deu."""
    row = _by_payment(session, payment, environment)
    if row is None:
        return "refund for unknown purchase"
    if row.status == "refunded":
        return "already refunded"
    row.status = "refunded"
    row.refunded_at = now
    product = PRODUCTS.get(row.product)
    if product and product.credits:
        credits.take_back(
            session,
            row.user_id,
            product.credits,
            ref=row.id,
            note=f"Reembolso: {product.label}",
            at=now,
        )
    elif product and product.plan:
        user = session.get(User, row.user_id)
        field = "ai_plan_until" if product.plan == IA else "essential_until"
        until = getattr(user, field, None) if user is not None else None
        if until and until > now:
            setattr(user, field, now)
    session.flush()
    return f"refunded {row.product}"


def _extend_plan(session: Session, user_id: str, paid_at: datetime, plan: str | None) -> None:
    # Idempotente por natureza: o mesmo pagamento avisado duas vezes chega ao
    # mesmo "pago até", em vez de somar dois meses.
    user = session.get(User, user_id)
    if user is None or plan is None:
        return
    field = "ai_plan_until" if plan == IA else "essential_until"
    until = paid_at + PLAN_PERIOD
    current = getattr(user, field)
    if current is None or current < until:
        setattr(user, field, until)
    session.flush()


class NoSubscription(Exception):
    """A conta não tem assinatura ativa para cancelar."""


def current_subscription(session: Session, user_id: str) -> PaymentCheckout | None:
    """A assinatura mais recente (plano no cartão) paga desta conta."""
    return session.execute(
        select(PaymentCheckout)
        .where(
            PaymentCheckout.user_id == user_id,
            PaymentCheckout.product.in_(SUBSCRIPTIONS),
            PaymentCheckout.status == "paid",
            PaymentCheckout.provider_customer_id.is_not(None),
        )
        .order_by(PaymentCheckout.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def cancel_renewal(
    session: Session, user_id: str, *, now: datetime | None = None
) -> datetime | None:
    """Cancela a renovação no Asaas. O plano continua até o fim do que foi
    pago (a data em ``ai_plan_until``/``essential_until`` não muda). Devolve
    até quando o plano vale."""
    now = now or datetime.now(UTC)
    row = current_subscription(session, user_id)
    user = session.get(User, user_id)
    if row is None or user is None:
        raise NoSubscription(user_id)
    try:
        with _client(row.environment) as client:
            listed = client.get(
                "/subscriptions",
                params={"customer": row.provider_customer_id, "status": "ACTIVE"},
            )
            if listed.status_code != 200:
                raise PaymentsUnavailable(f"asaas list subscriptions: {listed.status_code}")
            for sub in listed.json().get("data", []):
                deleted = client.delete(f"/subscriptions/{sub['id']}")
                if deleted.status_code not in (200, 404):
                    raise PaymentsUnavailable(f"asaas cancel: {deleted.status_code}")
    except httpx.HTTPError as exc:
        raise PaymentsUnavailable(f"asaas unreachable: {exc}") from exc
    user.renewal_canceled_at = now
    session.flush()
    plan = PRODUCTS[row.product].plan
    return user.ai_plan_until if plan == IA else user.essential_until


def checkout_status(session: Session, user_id: str, checkout_id: str) -> PaymentCheckout | None:
    row = session.get(PaymentCheckout, checkout_id)
    if row is None or row.user_id != user_id:
        return None
    return row


def webhook_queue(environment: str) -> str:
    """Se a fila de avisos do Asaas está ativa ("active"), parada
    ("interrupted") ou não deu para saber ("unknown")."""
    try:
        with _client(environment) as client:
            response = client.get("/webhooks", timeout=5)
        data = response.json().get("data", []) if response.status_code == 200 else None
    except (httpx.HTTPError, PaymentsUnavailable, ValueError):
        return "unknown"
    if not data:
        return "unknown"
    mine = [w for w in data if "/v1/payments/asaas/" in str(w.get("url", ""))] or data
    if any(w.get("interrupted") or not w.get("enabled", True) for w in mine):
        return "interrupted"
    return "active"
