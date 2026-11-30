"""Os planos: grátis (3 baralhos, 20 créditos só por assunto), Essencial (50 créditos por
mês) e com IA (500). Quem já tinha conta fica com o com IA de cortesia. E o
cadastro aberto, com convite opcional."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth import service as auth
from app.config import get_settings
from app.credits import service as credits
from app.db import SessionLocal
from app.main import app
from app.models import PaymentCheckout, User
from app.payments import service as payments
from tests.test_credits import deck_of, member

pytestmark = pytest.mark.real_tiers
client = TestClient(app)


class FakeClient:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, path, json):
        class R:
            status_code = 200

            def json(self_inner):
                return {"id": f"chk_{uuid.uuid4().hex[:10]}", "link": "https://pay/x"}

        return R()


@pytest.fixture(autouse=True)
def asaas(monkeypatch):
    monkeypatch.setattr(get_settings(), "beta_unlimited_generation", True)
    monkeypatch.setattr(get_settings(), "asaas_api_key", "chave")
    monkeypatch.setattr(payments, "_client", lambda environment="production": FakeClient())


def set_user(user_id: str, **fields) -> None:
    with SessionLocal() as session:
        user = session.get(User, user_id)
        for key, value in fields.items():
            setattr(user, key, value)
        session.commit()


def generate(headers: dict, user_id: str):
    return client.post(
        "/v1/generation/jobs",
        headers=headers,
        json={
            "source_type": "topic",
            "topic": "Fotossíntese",
            "target_deck_id": deck_of(user_id),
            "requested_count": 8,
        },
    )


def test_essential_has_50_a_month_and_no_deck_limit():
    user_id, headers = member()
    set_user(user_id, essential_until=datetime.now(UTC) + timedelta(days=10))
    wallet = client.get("/v1/credits", headers=headers).json()
    assert (wallet["tier"], wallet["plan_total"], wallet["deck_limit"]) == (
        "essencial",
        credits.ESSENTIAL_MONTHLY,
        None,
    )
    assert [p["tier"] for p in wallet["plans"]] == ["essencial", "ia"]
    assert wallet["plans"][0]["price_cents"] == 1990  # cheio; o cupom dá 9,90


def test_courtesy_is_the_ai_plan_until_it_ends():
    user_id, headers = member()
    set_user(user_id, complimentary_until=datetime(2100, 1, 1, tzinfo=UTC))
    assert client.get("/v1/credits", headers=headers).json()["plan_total"] == credits.PLAN_MONTHLY
    set_user(user_id, complimentary_until=datetime.now(UTC) - timedelta(minutes=1))
    assert client.get("/v1/credits", headers=headers).json()["tier"] == "gratis"


def test_paying_for_essential_unlocks_it_and_a_refund_ends_it():
    user_id, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "essential_month"})
    assert r.status_code == 200
    with SessionLocal() as session:
        provider = session.get(PaymentCheckout, r.json()["id"]).provider_checkout_id
        now = datetime.now(UTC)
        payments.handle_event(
            session,
            {"id": f"e{uuid.uuid4().hex}", "event": "CHECKOUT_PAID", "checkout": {"id": provider}},
            now=now,
        )
        payments.handle_event(
            session,
            {
                "id": f"e{uuid.uuid4().hex}",
                "event": "PAYMENT_CONFIRMED",
                "payment": {"id": "pay_e1", "checkoutSession": provider, "netValue": 9.41},
            },
            now=now,
        )
        session.commit()
    assert client.get("/v1/credits", headers=headers).json()["tier"] == "essencial"
    with SessionLocal() as session:
        payments.handle_event(
            session,
            {
                "id": f"e{uuid.uuid4().hex}",
                "event": "PAYMENT_REFUNDED",
                "payment": {"id": "pay_e1"},
            },
        )
        session.commit()
    assert client.get("/v1/credits", headers=headers).json()["tier"] == "gratis"


def test_open_signup_takes_an_optional_invite(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "invite_code", "CODIGO-VALIDO-1")
    monkeypatch.setattr(settings, "open_signup", True)
    monkeypatch.setattr(settings, "require_email_verification", False)
    assert client.get("/v1/auth/options").json()["invite_required"] is False

    body = {
        "email": f"{uuid.uuid4().hex[:8]}@example.com",
        "password": "senha-boa-1",
        "device_id": str(uuid.uuid4()),
    }
    assert client.post("/v1/auth/register", json=body).json()["status"] == "signed_in"
    # Um código digitado errado ainda é avisado.
    wrong = {**body, "email": f"x{body['email']}", "invite_code": "ERRADO"}
    assert client.post("/v1/auth/register", json=wrong).status_code in (400, 403)

    monkeypatch.setattr(settings, "open_signup", False)
    closed = {**body, "email": f"y{body['email']}"}
    assert client.post("/v1/auth/register", json=closed).status_code in (400, 403)
    # Anônimo continua fechado: sem e-mail, sem conta.
    with SessionLocal() as session, pytest.raises(auth.AccountRequired):
        auth.register_device(session, device_id=str(uuid.uuid4()), platform="web", attested=True)


def test_packs_are_only_for_subscribers():
    user_id, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_200"})
    assert r.status_code == 403
    assert r.json()["detail"] == "plan_required_for_packs"
    set_user(user_id, essential_until=datetime.now(UTC) + timedelta(days=5))
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_200"})
    assert r.status_code == 200


def test_free_has_20_credits_for_topics_only():
    user_id, headers = member()
    wallet = client.get("/v1/credits", headers=headers).json()
    assert (wallet["tier"], wallet["plan_total"], wallet["deck_limit"]) == ("gratis", 20, 3)
    assert generate(headers, user_id).status_code == 202  # 8 cards de um assunto
    assert client.get("/v1/credits", headers=headers).json()["total_left"] == 12
    for source in ("text", "pdf", "photo"):
        body = {
            "source_type": source,
            "target_deck_id": deck_of(user_id),
            "requested_count": 8,
            "topic": "Um texto colado longo o bastante" if source == "text" else None,
            "upload_key": None if source == "text" else f"uploads/{user_id}/x.pdf",
        }
        r = client.post("/v1/generation/jobs", headers=headers, json=body)
        assert r.status_code == 402, (source, r.text)
        assert r.json()["detail"]["code"] == "source_requires_plan"


def test_free_is_charged_up_to_the_balance_and_stops_at_zero():
    user_id, headers = member()
    with SessionLocal() as session:
        credits.hold(session, user_id, 15, kind="generation", ref="quase", note="x")
        session.commit()
    assert generate(headers, user_id).status_code == 202  # 8 cards com 5 créditos
    assert client.get("/v1/credits", headers=headers).json()["total_left"] == 0
    r = generate(headers, user_id)  # com zero, não gera
    assert r.status_code == 402
    assert r.json()["detail"]["code"] == "ai_credits_exhausted"


def test_a_generation_is_capped_at_50_cards():
    user_id, headers = member()
    body = {
        "source_type": "topic",
        "topic": "Fotossíntese",
        "target_deck_id": deck_of(user_id),
        "requested_count": 51,
    }
    assert client.post("/v1/generation/jobs", headers=headers, json=body).status_code == 422
    from app.generation import service as generation

    with SessionLocal() as session, pytest.raises(ValueError):
        generation.enqueue(
            session,
            user_id=user_id,
            source_type="topic",
            target_deck_id=deck_of(user_id),
            topic="Fotossíntese",
            requested_count=80,
        )


class SubsClient(FakeClient):
    def __init__(self):
        self.deleted: list[str] = []

    def get(self, path, params=None):
        class R:
            status_code = 200

            def json(self_inner):
                return {"data": [{"id": "sub_1"}]}

        return R()

    def delete(self, path):
        self.deleted.append(path)

        class R:
            status_code = 200

        return R()


def test_canceling_keeps_the_plan_until_the_end(monkeypatch):
    user_id, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "essential"})
    with SessionLocal() as session:
        provider = session.get(PaymentCheckout, r.json()["id"]).provider_checkout_id
        payments.handle_event(
            session,
            {
                "id": f"e{uuid.uuid4().hex}",
                "event": "CHECKOUT_PAID",
                "checkout": {"id": provider, "customer": "cus_9"},
            },
        )
        session.commit()
    wallet = client.get("/v1/credits", headers=headers).json()
    assert wallet["subscription_product"] == "essential" and wallet["subscription_renews"]

    fake = SubsClient()
    monkeypatch.setattr(payments, "_client", lambda environment="production": fake)
    r = client.post("/v1/payments/subscription/cancel", headers=headers)
    assert r.status_code == 200 and r.json()["plan_until"]
    assert fake.deleted == ["/subscriptions/sub_1"]
    wallet = client.get("/v1/credits", headers=headers).json()
    assert wallet["tier"] == "essencial"  # continua até o fim
    assert wallet["subscription_renews"] is False


def test_nothing_to_cancel_without_a_subscription():
    _, headers = member()
    assert client.post("/v1/payments/subscription/cancel", headers=headers).status_code == 404
