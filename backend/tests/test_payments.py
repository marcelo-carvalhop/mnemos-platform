"""Pagamentos pelo Asaas: o checkout é criado lá, e só o aviso libera."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.auth import service as auth
from app.config import get_settings
from app.credits import service as credits
from app.db import SessionLocal
from app.main import app
from app.models import User
from app.payments import service as payments

client = TestClient(app)
TOKEN = "segredo-do-webhook"
REAL_CLIENT = payments._client


class FakeResponse:
    def __init__(self, status_code: int, data: dict):
        self.status_code = status_code
        self._data = data
        self.text = str(data)

    def json(self):
        return self._data


class FakeClient:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, path, json):
        self.calls.append((path, json))
        n = len(self.calls)
        return FakeResponse(
            200, {"id": f"chk_{n}_{uuid.uuid4().hex[:6]}", "link": f"https://pay/{n}"}
        )


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "beta_unlimited_generation", True)
    monkeypatch.setattr(settings, "asaas_api_key", "chave-de-teste")
    monkeypatch.setattr(settings, "asaas_webhook_token", TOKEN)
    fake = FakeClient()
    monkeypatch.setattr(payments, "_client", lambda environment="production": fake)
    return fake


def member() -> tuple[str, dict]:
    with SessionLocal() as session:
        pair = auth.register_device(
            session, device_id=str(uuid.uuid4()), platform="android", attested=True
        )
        user_id, _ = auth.verify_access_token(pair.access_token)
        session.get(User, user_id).email = f"{uuid.uuid4().hex[:10]}@example.com"
        session.commit()
    return user_id, {"Authorization": f"Bearer {pair.access_token}"}


def notice(event: str, **body) -> dict:
    return {"id": f"evt_{uuid.uuid4().hex}", "event": event, **body}


def send(payload: dict, token: str | None = TOKEN):
    headers = {"asaas-access-token": token} if token else {}
    return client.post("/v1/payments/asaas/webhook", json=payload, headers=headers)


def test_a_pack_is_credited_only_when_asaas_says_it_was_paid(setup):
    user_id, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_150"})
    assert r.status_code == 200
    checkout_id = r.json()["id"]
    path, body = setup.calls[0]
    assert path == "/checkouts"
    assert body["chargeTypes"] == ["DETACHED"]
    assert body["billingTypes"] == ["PIX", "CREDIT_CARD"]
    assert body["items"][0]["value"] == 9.9
    assert body["externalReference"] == checkout_id
    assert body["callback"]["successUrl"].endswith(f"/carteira?pagamento={checkout_id}")

    status = client.get(f"/v1/payments/checkout/{checkout_id}", headers=headers).json()
    assert status["status"] == "pending"
    with SessionLocal() as session:
        assert credits.wallet(session, user_id).extra_left == 0

    with SessionLocal() as session:
        from app.models import PaymentCheckout

        provider_id = session.get(PaymentCheckout, checkout_id).provider_checkout_id
    paid = notice("CHECKOUT_PAID", checkout={"id": provider_id, "status": "PAID"})
    assert send(paid).status_code == 200
    assert send(paid).status_code == 200  # o mesmo aviso de novo
    assert send(notice("CHECKOUT_PAID", checkout={"id": provider_id})).status_code == 200

    with SessionLocal() as session:
        assert credits.wallet(session, user_id).extra_left == 150
    status = client.get(f"/v1/payments/checkout/{checkout_id}", headers=headers).json()
    assert status["status"] == "paid"


def test_notices_without_the_token_are_refused():
    assert send(notice("CHECKOUT_PAID", checkout={"id": "x"}), token=None).status_code == 401
    assert send(notice("CHECKOUT_PAID", checkout={"id": "x"}), token="errado").status_code == 401


def test_the_plan_is_recurring_and_renews_with_each_payment(setup):
    user_id, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "plan"})
    assert r.status_code == 200
    _, body = setup.calls[0]
    assert body["chargeTypes"] == ["RECURRENT"]
    assert body["billingTypes"] == ["CREDIT_CARD"]
    assert body["subscription"]["cycle"] == "MONTHLY"
    with SessionLocal() as session:
        from app.models import PaymentCheckout

        provider_id = session.get(PaymentCheckout, r.json()["id"]).provider_checkout_id

    send(notice("CHECKOUT_PAID", checkout={"id": provider_id, "customer": "cus_123"}))
    with SessionLocal() as session:
        first = session.get(User, user_id).ai_plan_until
    assert first is not None and first > datetime.now(UTC)

    # Mês seguinte: a cobrança da assinatura chega como PAYMENT_RECEIVED.
    later = datetime(2027, 1, 5, tzinfo=UTC)
    with SessionLocal() as session:
        payments.handle_event(
            session,
            notice(
                "PAYMENT_RECEIVED",
                payment={"id": "pay_2", "customer": "cus_123", "subscription": "sub_1"},
            ),
            now=later,
        )
        session.commit()
        assert session.get(User, user_id).ai_plan_until > later


def test_without_a_key_nothing_is_charged(monkeypatch):
    monkeypatch.setattr(get_settings(), "asaas_api_key", "")
    monkeypatch.setattr(payments, "_client", REAL_CLIENT)
    _, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_400"})
    assert r.status_code == 503
    assert r.json()["detail"] == "payments_unavailable"


def test_one_month_by_pix_grants_the_plan_without_renewing(setup):
    user_id, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "plan_month"})
    assert r.status_code == 200
    _, body = setup.calls[0]
    assert body["chargeTypes"] == ["DETACHED"]
    assert "PIX" in body["billingTypes"]
    with SessionLocal() as session:
        from app.models import PaymentCheckout

        provider_id = session.get(PaymentCheckout, r.json()["id"]).provider_checkout_id
    send(notice("CHECKOUT_PAID", checkout={"id": provider_id}))
    with SessionLocal() as session:
        assert session.get(User, user_id).ai_plan_until > datetime.now(UTC)


def test_without_a_pix_key_packs_go_by_card_only(setup, monkeypatch):
    monkeypatch.setattr(get_settings(), "asaas_pix", False)
    _, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_400"})
    assert r.status_code == 200
    _, body = setup.calls[0]
    assert body["billingTypes"] == ["CREDIT_CARD"]
    assert client.get("/v1/credits", headers=headers).json()["pix"] is False


def test_an_old_pack_is_no_longer_sold_but_an_open_purchase_of_it_still_pays_in_full(setup):
    user_id, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_200"})
    assert r.status_code == 422
    assert "pack_200" not in {
        p["product"] for p in client.get("/v1/credits", headers=headers).json()["packs"]
    }

    # Uma compra do pacote antigo, aberta antes da troca, paga depois dela.
    checkout_id = client.post(
        "/v1/payments/checkout", headers=headers, json={"product": "pack_150"}
    ).json()["id"]
    with SessionLocal() as session:
        from app.models import PaymentCheckout

        row = session.get(PaymentCheckout, checkout_id)
        row.product = "pack_200"
        provider_id = row.provider_checkout_id
        session.commit()
    assert send(notice("CHECKOUT_PAID", checkout={"id": provider_id})).status_code == 200
    with SessionLocal() as session:
        assert credits.wallet(session, user_id).extra_left == 200
