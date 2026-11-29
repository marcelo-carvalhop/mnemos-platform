"""O admin: fechado para todo mundo, aberto só com e-mail na lista, autenticador
cadastrado no servidor e o código certo. E as contas de teste, que pagam no
sandbox sem ninguém perceber a diferença."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.admin import totp
from app.auth import service as auth
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import AdminEvent, PaymentCheckout, User
from app.payments import service as payments

client = TestClient(app)
SANDBOX_TOKEN = "token-do-sandbox"


class FakeResponse:
    def __init__(self, data: dict):
        self.status_code = 200
        self._data = data
        self.text = str(data)

    def json(self):
        return self._data


class FakeClient:
    """Lembra em qual ambiente cada checkout foi criado."""

    def __init__(self):
        self.envs: list[str] = []
        self.env = "production"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, path, json):
        self.envs.append(self.env)
        return FakeResponse({"id": f"chk_{uuid.uuid4().hex[:10]}", "link": "https://pay/x"})

    def get(self, path, timeout=None):
        return FakeResponse({"data": [{"url": "x/v1/payments/asaas/webhook", "enabled": True}]})


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "beta_unlimited_generation", True)
    monkeypatch.setattr(settings, "asaas_api_key", "chave-producao")
    monkeypatch.setattr(settings, "asaas_sandbox_api_key", "chave-sandbox")
    monkeypatch.setattr(settings, "asaas_sandbox_webhook_token", SANDBOX_TOKEN)
    fake = FakeClient()

    def factory(environment="production"):
        fake.env = environment
        return fake

    monkeypatch.setattr(payments, "_client", factory)
    return fake


def member(email: str | None = None) -> tuple[User, dict]:
    with SessionLocal() as session:
        pair = auth.register_device(
            session, device_id=str(uuid.uuid4()), platform="android", attested=True
        )
        user_id, _ = auth.verify_access_token(pair.access_token)
        user = session.get(User, user_id)
        user.email = email or f"{uuid.uuid4().hex[:10]}@example.com"
        session.commit()
        session.refresh(user)
        session.expunge(user)
    return user, {"Authorization": f"Bearer {pair.access_token}"}


def make_admin(monkeypatch) -> tuple[User, dict, str]:
    user, headers = member(f"admin-{uuid.uuid4().hex[:8]}@example.com")
    secret = totp.new_secret()
    with SessionLocal() as session:
        session.get(User, user.id).admin_totp_secret = secret
        session.commit()
    monkeypatch.setattr(get_settings(), "admin_emails", f"outro@x.com, {user.email.upper()}")
    return user, headers, secret


def code(secret: str) -> str:
    return totp.code_at(secret, int(time.time() // totp.STEP))


def open_admin(headers: dict, secret: str) -> dict:
    r = client.post("/v1/admin/session", headers=headers, json={"code": code(secret)})
    assert r.status_code == 200, r.text
    return {**headers, "X-Admin-Session": r.json()["token"]}


def events(actor_id: str) -> list[str]:
    with SessionLocal() as session:
        return list(
            session.execute(
                select(AdminEvent.action).where(AdminEvent.actor_id == actor_id)
            ).scalars()
        )


def test_the_totp_matches_the_rfc_vector():
    # RFC 6238, apêndice B: segredo "12345678901234567890", T = 59 s.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp.code_at(secret, 59 // 30) == "287082"
    assert totp.match(secret, "287082", 59) == 1
    assert totp.match(secret, "000000", 59) is None


def test_nobody_else_sees_the_admin(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_emails", "")
    assert client.get("/v1/admin/overview").status_code == 404
    assert client.post("/v1/admin/session", json={"code": "123456"}).status_code == 404

    user, headers = member()
    assert client.get("/v1/admin/overview", headers=headers).status_code == 404
    assert (
        client.post("/v1/admin/session", headers=headers, json={"code": "123456"}).status_code
        == 404
    )
    # A tentativa fica no registro (uma vez a cada 10 minutos por conta).
    assert events(user.id) == ["denied"]
    # E as rotas não aparecem na documentação da API.
    assert not [p for p in app.openapi()["paths"] if p.startswith("/v1/admin")]


def test_an_email_on_the_list_without_an_authenticator_is_not_admin(monkeypatch):
    user, headers = member()
    monkeypatch.setattr(get_settings(), "admin_emails", user.email)
    assert (
        client.post("/v1/admin/session", headers=headers, json={"code": "123456"}).status_code
        == 404
    )


def test_entering_needs_the_code_and_a_session(monkeypatch):
    user, headers, secret = make_admin(monkeypatch)
    # Logado e na lista, mas sem sessão de admin: ainda não entra.
    assert client.get("/v1/admin/overview", headers=headers).status_code == 401
    wrong = client.post("/v1/admin/session", headers=headers, json={"code": "000000"})
    assert wrong.status_code == 400
    admin = open_admin(headers, secret)
    assert client.get("/v1/admin/me", headers=admin).json()["email"] == user.email
    assert client.get("/v1/admin/overview?days=7", headers=admin).status_code == 200
    # A sessão de admin é de quem abriu: com o login de outra conta não vale.
    _, other = member()
    stolen = {**other, "X-Admin-Session": admin["X-Admin-Session"]}
    assert client.get("/v1/admin/overview", headers=stolen).status_code == 404
    assert client.post("/v1/admin/logout", headers=admin).status_code == 200
    assert client.get("/v1/admin/overview", headers=admin).status_code == 401
    assert "code_failed" in events(user.id) and "login" in events(user.id)


def test_five_wrong_codes_lock_the_door(monkeypatch):
    _, headers, secret = make_admin(monkeypatch)
    for _ in range(4):
        r = client.post("/v1/admin/session", headers=headers, json={"code": "000000"})
        assert r.status_code == 400
    assert (
        client.post("/v1/admin/session", headers=headers, json={"code": "000000"}).status_code
        == 429
    )
    locked = client.post("/v1/admin/session", headers=headers, json={"code": code(secret)})
    assert locked.status_code == 429


def test_a_test_account_pays_in_the_sandbox(monkeypatch, setup):
    _, headers, secret = make_admin(monkeypatch)
    admin = open_admin(headers, secret)
    person, person_headers = member()

    body = {"enabled": True, "email": "outro@example.com", "reason": "testar", "code": code(secret)}
    r = client.post(f"/v1/admin/accounts/{person.id}/test-mode", headers=admin, json=body)
    assert r.status_code == 400  # o e-mail digitado precisa ser o da conta
    body["email"] = person.email.upper()
    r = client.post(f"/v1/admin/accounts/{person.id}/test-mode", headers=admin, json=body)
    assert r.status_code == 200 and r.json()["test"] is True
    assert client.get("/v1/credits", headers=person_headers).json()["pix"] is False

    r = client.post("/v1/payments/checkout", headers=person_headers, json={"product": "pack_200"})
    assert r.status_code == 200
    assert setup.envs[-1] == "sandbox"
    with SessionLocal() as session:
        row = session.get(PaymentCheckout, r.json()["id"])
        assert row.environment == "sandbox"
        provider = row.provider_checkout_id

    # O aviso de produção não enxerga uma compra do sandbox, e vice-versa.
    paid = {"id": f"evt_{uuid.uuid4().hex}", "event": "CHECKOUT_PAID", "checkout": {"id": provider}}
    r = client.post(
        "/v1/payments/asaas/sandbox/webhook", json=paid, headers={"asaas-access-token": "errado"}
    )
    assert r.status_code == 401
    with SessionLocal() as session:
        assert payments.handle_event(session, paid, environment="production") == "unknown checkout"
        session.rollback()
    r = client.post(
        "/v1/payments/asaas/sandbox/webhook",
        json=paid,
        headers={"asaas-access-token": SANDBOX_TOKEN},
    )
    assert r.status_code == 200
    assert client.get("/v1/credits", headers=person_headers).json()["extra_left"] == 200

    # Fica fora da receita de produção e aparece no sandbox.
    prod = client.get("/v1/admin/payments?environment=production", headers=admin).json()
    assert all(line["id"] != row.id for line in prod["rows"])
    sbx = client.get("/v1/admin/payments?environment=sandbox", headers=admin).json()
    assert any(line["id"] == row.id and line["status"] == "paid" for line in sbx["rows"])

    log = client.get("/v1/admin/audit?type=test", headers=admin).json()
    assert any(person.email in line["target"] for line in log["lines"])


def test_a_refund_takes_the_credits_back(setup):
    person, headers = member()
    r = client.post("/v1/payments/checkout", headers=headers, json={"product": "pack_500"})
    checkout_id = r.json()["id"]
    with SessionLocal() as session:
        provider = session.get(PaymentCheckout, checkout_id).provider_checkout_id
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
                "event": "PAYMENT_RECEIVED",
                "payment": {
                    "id": "pay_r1",
                    "checkoutSession": provider,
                    "billingType": "PIX",
                    "netValue": 18.91,
                },
            },
            now=now,
        )
        session.commit()
        row = session.get(PaymentCheckout, checkout_id)
        assert (row.net_cents, row.billing_type, row.provider_payment_id) == (1891, "PIX", "pay_r1")
    assert client.get("/v1/credits", headers=headers).json()["extra_left"] == 500
    with SessionLocal() as session:
        payments.handle_event(
            session,
            {
                "id": f"e{uuid.uuid4().hex}",
                "event": "PAYMENT_REFUNDED",
                "payment": {"id": "pay_r1"},
            },
            now=now,
        )
        session.commit()
        assert session.get(PaymentCheckout, checkout_id).status == "refunded"
    wallet = client.get("/v1/credits", headers=headers).json()
    assert wallet["extra_left"] == 0


def test_the_admin_log_cannot_be_changed_or_deleted(monkeypatch):
    user, headers, secret = make_admin(monkeypatch)
    open_admin(headers, secret)
    with SessionLocal() as session:
        with pytest.raises(DBAPIError):
            session.execute(text("UPDATE admin_events SET detail = 'x'"))
        session.rollback()
        with pytest.raises(DBAPIError):
            session.execute(text("DELETE FROM admin_events"))
        session.rollback()


def test_invites_are_created_with_a_code_shown_once(monkeypatch):
    _, headers, secret = make_admin(monkeypatch)
    admin = open_admin(headers, secret)
    r = client.post(
        "/v1/admin/invites",
        headers=admin,
        json={"label": f"Turma {uuid.uuid4().hex[:4]}", "max_uses": 30, "code": code(secret)},
    )
    assert r.status_code == 200, r.text
    created = r.json()
    assert len(created["invite_code"]) == 14
    assert created["invite"]["hint"] == created["invite_code"][:4]
    listed = client.get("/v1/admin/invites", headers=admin).json()["invites"]
    assert "invite_code" not in str(listed)
    r = client.post(
        f"/v1/admin/invites/{created['invite']['id']}/revoke",
        headers=admin,
        json={"code": code(secret)},
    )
    assert any(i["id"] == created["invite"]["id"] and i["revoked"] for i in r.json()["invites"])


def test_credits_can_be_given_back_by_an_admin(monkeypatch):
    _, headers, secret = make_admin(monkeypatch)
    admin = open_admin(headers, secret)
    person, person_headers = member()
    r = client.post(
        f"/v1/admin/accounts/{person.id}/credits",
        headers=admin,
        json={"amount": 24, "reason": "PDF lido errado", "code": code(secret)},
    )
    assert r.status_code == 200
    assert client.get("/v1/credits", headers=person_headers).json()["extra_left"] == 24
    lists = client.get("/v1/admin/accounts?filter=all", headers=admin).json()
    assert any(row["id"] == person.id for row in lists["rows"])
    detail = client.get(f"/v1/admin/accounts/{person.id}", headers=admin).json()
    assert detail["audit"][0]["detail"].startswith("Deu 24 créditos")
