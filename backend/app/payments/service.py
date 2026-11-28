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
from app.payments.products import PRODUCTS, Product

log = logging.getLogger("app.payments")

# Um mês pago empurra o plano para 32 dias depois do pagamento: um dia de
# folga para a cobrança seguinte cair sem a IA pausar no meio.
PLAN_PERIOD = timedelta(days=32)
_ITEM_IMAGE = base64.b64encode((Path(__file__).parent / "item.png").read_bytes()).decode()


class PaymentsUnavailable(Exception):
    """Sem chave configurada, ou o Asaas recusou/não respondeu."""


class UnknownProduct(Exception):
    pass


def _client() -> httpx.Client:
    settings = get_settings()
    if not settings.asaas_api_key:
        raise PaymentsUnavailable("ASAAS_API_KEY not set")
    return httpx.Client(
        base_url=settings.asaas_base_url.rstrip("/"),
        headers={
            "access_token": settings.asaas_api_key,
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

    row = PaymentCheckout(
        id=secrets.token_hex(18),
        user_id=user_id,
        product=product.key,
        value_cents=product.price_cents,
        credits=product.credits,
        status="pending",
        created_at=now,
    )
    body = _checkout_body(product, row.id, user.email, now)
    try:
        with _client() as client:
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


def _checkout_body(product: Product, checkout_id: str, email: str, now: datetime) -> dict:
    base = get_settings().public_web_url.rstrip("/")
    back = f"{base}/carteira?pagamento={checkout_id}"
    body: dict = {
        # Recorrente só no cartão (regra do Asaas); avulso aceita Pix.
        "billingTypes": (
            ["PIX", "CREDIT_CARD"]
            if get_settings().asaas_pix and not product.recurring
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
    if product.recurring:
        return f"{credits.PLAN_MONTHLY} créditos de IA por mês no Mnemos"
    if product.grants_plan:
        return f"Um mês de plano com IA: {credits.PLAN_MONTHLY} créditos"
    return f"{product.credits} créditos de IA no Mnemos, sem validade"


def token_valid(received: str | None) -> bool:
    expected = get_settings().asaas_webhook_token
    if not expected or not received:
        return False
    return hmac.compare_digest(received.encode(), expected.encode())


def handle_event(session: Session, payload: dict, *, now: datetime | None = None) -> str:
    """Processa um aviso do Asaas. Devolve o que fez (para o log)."""
    now = now or datetime.now(UTC)
    event_id = str(payload.get("id") or "")
    event = str(payload.get("event") or "")
    if not event_id:
        return "ignored: no id"
    try:
        with session.begin_nested():
            session.add(PaymentEvent(id=event_id[:120], event=event[:40], received_at=now))
            session.flush()
    except IntegrityError:
        return "duplicate"

    if event == "CHECKOUT_PAID":
        return _checkout_paid(session, payload.get("checkout") or {}, now)
    if event in ("PAYMENT_CONFIRMED", "PAYMENT_RECEIVED"):
        return _payment_received(session, payload.get("payment") or {}, now)
    if event in ("CHECKOUT_CANCELED", "CHECKOUT_EXPIRED"):
        row = _by_checkout(session, (payload.get("checkout") or {}).get("id"))
        if row is not None and row.status == "pending":
            row.status = "canceled" if event == "CHECKOUT_CANCELED" else "expired"
            session.flush()
        return f"checkout {event.lower()}"
    return f"ignored: {event}"


def _by_checkout(session: Session, provider_id: str | None) -> PaymentCheckout | None:
    if not provider_id:
        return None
    return session.execute(
        select(PaymentCheckout).where(PaymentCheckout.provider_checkout_id == provider_id)
    ).scalar_one_or_none()


def _checkout_paid(session: Session, checkout: dict, now: datetime) -> str:
    row = _by_checkout(session, checkout.get("id"))
    if row is None:
        return "unknown checkout"
    customer = checkout.get("customer")
    if isinstance(customer, dict):
        customer = customer.get("id")
    if customer and not row.provider_customer_id:
        row.provider_customer_id = str(customer)
    if row.status != "paid":
        row.status = "paid"
        row.paid_at = now
    product = PRODUCTS.get(row.product)
    if product and product.credits:
        credits.grant_extra(
            session, row.user_id, product.credits, ref=row.id, note=product.label, at=now
        )
    elif product and product.grants_plan:
        _extend_plan(session, row.user_id, now)
    session.flush()
    return f"paid {row.product}"


def _payment_received(session: Session, payment: dict, now: datetime) -> str:
    """Cobranças da assinatura nos meses seguintes renovam o plano."""
    if not payment.get("subscription"):
        return "ignored: not a subscription payment"
    customer = payment.get("customer")
    row = None
    if customer:
        row = session.execute(
            select(PaymentCheckout)
            .where(
                PaymentCheckout.provider_customer_id == str(customer),
                PaymentCheckout.product == "plan",  # só a assinatura renova
            )
            .order_by(PaymentCheckout.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
    if row is None:
        return "subscription payment for unknown customer"
    _extend_plan(session, row.user_id, now)
    return "plan renewed"


def _extend_plan(session: Session, user_id: str, paid_at: datetime) -> None:
    # Idempotente por natureza: o mesmo pagamento avisado duas vezes chega ao
    # mesmo "pago até", em vez de somar dois meses.
    user = session.get(User, user_id)
    if user is None:
        return
    until = paid_at + PLAN_PERIOD
    if user.ai_plan_until is None or user.ai_plan_until < until:
        user.ai_plan_until = until
    session.flush()


def checkout_status(session: Session, user_id: str, checkout_id: str) -> PaymentCheckout | None:
    row = session.get(PaymentCheckout, checkout_id)
    if row is None or row.user_id != user_id:
        return None
    return row
