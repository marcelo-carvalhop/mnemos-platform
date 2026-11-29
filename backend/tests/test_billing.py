"""Pagar com menos dados: nome e CPF uma vez (guardados), o cliente no Asaas
criado uma vez, checkout de cartão já preenchido e Pix mostrado no Mnemos."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import PaymentCheckout, User
from app.payments import service as payments
from tests.test_credits import member

pytestmark = pytest.mark.real_tiers
client = TestClient(app)
CPF = "52998224725"  # válido (dígitos verificadores certos)


class R:
    def __init__(self, data, code=200):
        self.status_code = code
        self._data = data
        self.text = str(data)

    def json(self):
        return self._data


class FakeAsaas:
    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, path, json):
        self.calls.append(("POST", path, json))
        if path == "/customers":
            return R({"id": f"cus_{uuid.uuid4().hex[:8]}"})
        if path == "/payments":
            return R({"id": f"pay_{uuid.uuid4().hex[:8]}", "invoiceUrl": "https://inv/p"})
        if path == "/subscriptions":
            return R({"id": f"sub_{uuid.uuid4().hex[:8]}"})
        return R({"id": f"chk_{uuid.uuid4().hex[:8]}", "link": "https://pay/x"})

    def get(self, path, params=None, timeout=None):
        self.calls.append(("GET", path, None))
        if path.startswith("/subscriptions/"):
            return R(
                {"data": [{"id": f"pay_{uuid.uuid4().hex[:8]}", "invoiceUrl": "https://inv/s"}]}
            )
        return R(
            {
                "encodedImage": "iVBORw0KGgo=",
                "payload": "000201...6304ABCD",
                "expirationDate": "2026-12-01 23:59:59",
            }
        )


@pytest.fixture(autouse=True)
def asaas(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "asaas_api_key", "chave")
    monkeypatch.setattr(settings, "asaas_pix", True)
    fake = FakeAsaas()
    monkeypatch.setattr(payments, "_client", lambda environment="production": fake)
    return fake


def subscriber(user_id: str) -> None:
    with SessionLocal() as session:
        session.get(User, user_id).essential_until = datetime.now(UTC) + timedelta(days=10)
        session.commit()


def test_the_cpf_is_checked_and_kept_masked():
    assert payments.valid_cpf("529.982.247-25")
    assert not payments.valid_cpf("111.111.111-11")
    assert not payments.valid_cpf("529.982.247-24")
    _, headers = member()
    assert client.get("/v1/payments/profile", headers=headers).json()["ready"] is False
    bad = client.put(
        "/v1/payments/profile", headers=headers, json={"name": "Ana Souza", "cpf": "123.456.789-00"}
    )
    assert bad.status_code == 422
    ok = client.put(
        "/v1/payments/profile",
        headers=headers,
        json={"name": "Ana  Souza", "cpf": "529.982.247-25"},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body == {"ready": True, "name": "Ana Souza", "cpf": "***.982.247-**"}


def test_the_card_goes_to_the_invoice_and_the_customer_is_made_once(asaas):
    """Com nome e CPF guardados, o cartão vai pela fatura do Asaas (comprador já
    preenchido), não pelo Checkout, que exigiria endereço e telefone."""
    user_id, headers = member()
    client.put("/v1/payments/profile", headers=headers, json={"name": "Ana Souza", "cpf": CPF})
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "plan"})
    assert r.status_code == 200 and r.json()["link"] == "https://inv/s"
    subscriber(user_id)
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_200"})
    assert r.status_code == 200 and r.json()["link"] == "https://inv/p"
    customers = [c for c in asaas.calls if c[1] == "/customers"]
    assert len(customers) == 1 and customers[0][2]["cpfCnpj"] == CPF
    sub = next(c for c in asaas.calls if c[1] == "/subscriptions")
    assert sub[2]["billingType"] == "CREDIT_CARD" and sub[2]["cycle"] == "MONTHLY"
    assert "/carteira?pagamento=" in sub[2]["callback"]["successUrl"]
    assert not [c for c in asaas.calls if c[1] == "/checkouts"]
    with SessionLocal() as session:
        row = session.get(PaymentCheckout, r.json()["id"])
        provider = row.provider_payment_id
        payments.handle_event(
            session,
            {
                "id": f"e{uuid.uuid4().hex}",
                "event": "PAYMENT_CONFIRMED",
                "payment": {"id": provider, "billingType": "CREDIT_CARD", "netValue": 9.41},
            },
        )
        session.commit()
    assert client.get("/v1/credits", headers=headers).json()["extra_left"] == 200


def test_pix_without_a_profile_asks_for_it():
    user_id, headers = member()
    subscriber(user_id)
    r = client.post("/v1/payments/pix", headers=headers, json={"product": "pack_200"})
    assert r.status_code == 409 and r.json()["detail"] == "profile_required"


def test_pix_shows_the_qr_and_credits_arrive_with_the_notice(asaas):
    user_id, headers = member()
    subscriber(user_id)
    client.put("/v1/payments/profile", headers=headers, json={"name": "Ana Souza", "cpf": CPF})
    r = client.post("/v1/payments/pix", headers=headers, json={"product": "pack_200"})
    assert r.status_code == 200, r.text
    pix = r.json()
    assert pix["payload"].startswith("000201") and pix["qr_png"] and pix["value_cents"] == 990
    with SessionLocal() as session:
        row = session.get(PaymentCheckout, pix["id"])
        assert row.status == "pending" and row.provider_payment_id.startswith("pay_")
        payments.handle_event(
            session,
            {
                "id": f"e{uuid.uuid4().hex}",
                "event": "PAYMENT_RECEIVED",
                "payment": {"id": row.provider_payment_id, "billingType": "PIX", "netValue": 8.91},
            },
        )
        session.commit()
    status = client.get(f"/v1/payments/checkout/{pix['id']}", headers=headers).json()
    assert status["status"] == "paid"
    assert client.get("/v1/credits", headers=headers).json()["extra_left"] == 200
