"""Continuar com Google: entra quem já tem conta com o mesmo e-mail (e liga as
duas), cria conta grátis para quem não tem, e recusa token que não confere."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth import service as auth
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import User

pytestmark = pytest.mark.real_tiers
client = TestClient(app)
TOKENS: dict[str, dict] = {}


@pytest.fixture(autouse=True)
def google(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "cliente.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "open_signup", True)
    monkeypatch.setattr(settings, "require_email_verification", False)

    def verify(credential: str) -> dict:
        if credential not in TOKENS:
            raise auth.GoogleTokenInvalid("bad signature")
        return TOKENS[credential]

    monkeypatch.setattr(auth, "verify_google", verify)


def token_for(email: str, sub: str | None = None) -> str:
    credential = f"token-{uuid.uuid4().hex}"
    TOKENS[credential] = {"sub": sub or uuid.uuid4().hex, "email": email, "email_verified": True}
    return credential


def sign_in(credential: str, **extra):
    body = {"credential": credential, "device_id": str(uuid.uuid4()), **extra}
    return client.post("/v1/auth/google", json=body)


def test_options_tell_the_client_id():
    assert client.get("/v1/auth/options").json()["google_client_id"].endswith(".com")


def test_a_new_google_account_creates_a_free_account():
    email = f"g-{uuid.uuid4().hex[:8]}@gmail.com"
    r = sign_in(token_for(email))
    assert r.status_code == 200 and r.json()["created"] is True
    headers = {"Authorization": f"Bearer {r.json()['tokens']['access_token']}"}
    assert client.get("/v1/credits", headers=headers).json()["tier"] == "gratis"
    with SessionLocal() as session:
        user = session.execute(select(User).where(User.email == email)).scalar_one()
        assert user.password_hash is None and user.email_verified_at is not None


def test_an_existing_email_is_linked_not_duplicated():
    email = f"g-{uuid.uuid4().hex[:8]}@gmail.com"
    body = {"email": email, "password": "senha-boa-1", "device_id": str(uuid.uuid4())}
    assert client.post("/v1/auth/register", json=body).status_code == 200
    sub = uuid.uuid4().hex
    r = sign_in(token_for(email.upper(), sub=sub))
    assert r.status_code == 200 and r.json()["created"] is False
    # Da próxima vez entra pelo sub, mesmo que o e-mail no Google mude.
    r = sign_in(token_for(f"outro-{email}", sub=sub))
    assert r.status_code == 200 and r.json()["created"] is False
    with SessionLocal() as session:
        assert len(session.execute(select(User).where(User.google_sub == sub)).all()) == 1


def test_a_forged_token_is_refused():
    assert sign_in("token-inventado-que-nao-existe").status_code == 401


def test_a_wrong_invite_code_is_still_refused():
    r = sign_in(token_for(f"g-{uuid.uuid4().hex[:8]}@gmail.com"), invite_code="ERRADO")
    assert r.status_code == 403


def test_with_email_signup_off_only_google_creates_accounts(monkeypatch):
    """Sem confirmação de e-mail, conta nova só pelo Google; quem já tem senha
    continua entrando com ela."""
    settings = get_settings()
    email = f"s-{uuid.uuid4().hex[:8]}@example.com"
    body = {"email": email, "password": "senha-longa-1", "device_id": str(uuid.uuid4())}
    assert client.post("/v1/auth/register", json=body).status_code == 200
    monkeypatch.setattr(settings, "email_signup", False)
    assert client.get("/v1/auth/options").json()["email_signup"] is False
    other = {**body, "email": f"n-{uuid.uuid4().hex[:8]}@example.com"}
    r = client.post("/v1/auth/register", json=other)
    assert r.status_code == 403 and r.json()["detail"] == "email_signup_closed"
    assert client.post("/v1/auth/login", json=body).status_code == 200
    assert sign_in(token_for(f"g-{uuid.uuid4().hex[:8]}@gmail.com")).json()["created"] is True
