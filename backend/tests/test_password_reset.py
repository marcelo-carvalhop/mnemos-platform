"""Esqueci minha senha: link por e-mail, uma vez só, por uma hora."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.auth import mail
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import User

client = TestClient(app)


@pytest.fixture(autouse=True)
def open_server(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "invite_code", "")
    monkeypatch.setattr(settings, "require_invite", False)
    monkeypatch.setattr(settings, "require_email_verification", False)
    monkeypatch.setattr(settings, "smtp_host", "")


@pytest.fixture
def outbox(monkeypatch):
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(mail, "send_password_reset", lambda to, token: sent.append((to, token)))
    return sent


def did() -> str:
    return str(uuid.uuid4())


def account(password: str = "senha-antiga-1") -> str:
    email = f"pessoa-{uuid.uuid4().hex[:10]}@example.com"
    r = client.post(
        "/v1/auth/register",
        json={"email": email, "password": password, "device_id": did(), "invite_code": None},
    )
    assert r.status_code == 200, r.text
    return email


def login(email: str, password: str):
    return client.post(
        "/v1/auth/login", json={"email": email, "password": password, "device_id": did()}
    )


def test_the_link_sets_a_new_password_and_ends_other_sessions(outbox):
    email = account()
    old = login(email, "senha-antiga-1").json()

    r = client.post("/v1/auth/forgot-password", json={"email": email.upper()})
    assert r.status_code == 202
    assert [to for to, _ in outbox] == [email]
    token = outbox[0][1]

    done = client.post(
        "/v1/auth/reset-password",
        json={"token": token, "password": "senha-nova-22", "device_id": did()},
    )
    assert done.status_code == 200
    assert done.json()["access_token"]

    assert login(email, "senha-antiga-1").status_code == 401
    assert login(email, "senha-nova-22").status_code == 200
    # A sessão antiga não renova mais.
    refreshed = client.post(
        "/v1/auth/refresh", json={"refresh_token": old["refresh_token"]}
    )
    assert refreshed.status_code in (401, 403)

    # O link vale uma vez só.
    again = client.post(
        "/v1/auth/reset-password",
        json={"token": token, "password": "outra-senha-33", "device_id": did()},
    )
    assert again.status_code == 400


def test_unknown_address_gets_the_same_answer(outbox):
    r = client.post("/v1/auth/forgot-password", json={"email": "ninguem@example.com"})
    assert r.status_code == 202
    assert r.json() == {"status": "sent_if_registered"}
    assert outbox == []


def test_an_old_link_expires(outbox):
    email = account()
    client.post("/v1/auth/forgot-password", json={"email": email})
    token = outbox[0][1]
    with SessionLocal() as session:
        session.execute(
            update(User)
            .where(User.email == email)
            .values(password_reset_sent_at=datetime.now(UTC) - timedelta(hours=2))
        )
        session.commit()
    r = client.post(
        "/v1/auth/reset-password",
        json={"token": token, "password": "senha-nova-22", "device_id": did()},
    )
    assert r.status_code == 400


def test_a_second_request_within_a_minute_sends_nothing_new(outbox):
    email = account()
    client.post("/v1/auth/forgot-password", json={"email": email})
    client.post("/v1/auth/forgot-password", json={"email": email})
    assert len(outbox) == 1


def test_short_passwords_are_refused(outbox):
    email = account()
    client.post("/v1/auth/forgot-password", json={"email": email})
    r = client.post(
        "/v1/auth/reset-password",
        json={"token": outbox[0][1], "password": "curta", "device_id": did()},
    )
    assert r.status_code == 422
