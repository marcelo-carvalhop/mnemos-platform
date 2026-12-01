"""Invite-only accounts with email confirmation — end to end through the API."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth import mail
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import User

client = TestClient(app)
INVITE = "abc123def456"


@pytest.fixture
def invite_only(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "invite_code", INVITE)
    monkeypatch.setattr(settings, "require_email_verification", True)
    monkeypatch.setattr(settings, "smtp_host", "")


@pytest.fixture
def outbox(monkeypatch):
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(mail, "send_verification", lambda to, token: sent.append((to, token)))
    return sent


def email() -> str:
    return f"pessoa-{uuid.uuid4().hex[:10]}@example.com"


def did() -> str:
    return str(uuid.uuid4())


def register(address: str, *, invite: str | None = INVITE, password: str = "senha-forte-1"):
    return client.post(
        "/v1/auth/register",
        json={
            "email": address,
            "password": password,
            "device_id": did(),
            "invite_code": invite,
        },
    )


def login(address: str, password: str = "senha-forte-1"):
    return client.post(
        "/v1/auth/login", json={"email": address, "password": password, "device_id": did()}
    )


def confirm(address: str, code: str):
    return client.post(
        "/v1/auth/verify-code", json={"email": address, "code": code, "device_id": did()}
    )


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def age_code(address: str) -> None:
    with SessionLocal() as db:
        user = db.execute(select(User).where(User.email == address)).scalar_one()
        user.email_verification_sent_at = user.email_verification_sent_at.replace(year=2000)
        db.commit()


def test_options_say_what_signing_up_needs(invite_only):
    body = client.get("/v1/auth/options").json()
    assert body["invite_required"] is True and body["email_verification_required"] is True


def test_a_wrong_invite_is_refused_before_anything_else(invite_only, outbox):
    response = register(email(), invite="errado")
    assert response.status_code == 403
    assert response.json()["detail"] == "invite_invalid"
    assert outbox == []


def test_the_invite_ignores_case_and_spaces(invite_only, outbox):
    response = register(email(), invite=f"  {INVITE.upper()} ")
    assert response.status_code == 200, response.text


def test_signup_sends_a_code_and_login_waits_for_it(invite_only, outbox):
    address = email()
    response = register(address)
    assert response.status_code == 200, response.text
    assert response.json() == {"status": "verification_sent", "email": address, "tokens": None}
    assert [to for to, _ in outbox] == [address]
    code = outbox[0][1]
    assert len(code) == 6 and code.isdigit()

    refused = login(address)
    assert refused.status_code == 403
    assert refused.json()["detail"] == "email_not_verified"
    # A wrong password must not reveal that the address is pending.
    assert login(address, "outra-senha-9").status_code == 401

    bad = confirm(address, wrong(code))
    assert bad.status_code == 400 and bad.json()["detail"] == "code_invalid"

    # Typed with a space in the middle, as the email shows it to some people.
    confirmed = confirm(address, f"{code[:3]} {code[3:]}")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["email"] == address
    assert confirmed.json()["tokens"]["access_token"]

    assert login(address).status_code == 200
    # Single use.
    assert confirm(address, code).json()["detail"] == "code_invalid"


def test_a_confirmed_address_cannot_be_registered_again(invite_only, outbox):
    address = email()
    register(address)
    confirm(address, outbox[0][1])
    assert register(address).status_code == 409


def test_registering_an_unconfirmed_address_again_replaces_the_code(invite_only, outbox):
    address = email()
    register(address, password="primeira-senha")
    register(address, password="segunda-senha")
    first, second = outbox[0][1], outbox[1][1]
    if first != second:
        assert confirm(address, first).status_code == 400
    assert confirm(address, second).status_code == 200
    assert login(address, "segunda-senha").status_code == 200
    assert login(address, "primeira-senha").status_code == 401


def test_too_many_wrong_codes_kill_the_code_until_a_new_one(invite_only, outbox):
    address = email()
    register(address)
    code = outbox[0][1]
    details = [confirm(address, wrong(code)).json()["detail"] for _ in range(5)]
    assert details == ["code_invalid"] * 4 + ["code_attempts"]
    # Even the right code is refused now.
    assert confirm(address, code).json()["detail"] == "code_attempts"

    age_code(address)
    assert client.post("/v1/auth/resend-verification", json={"email": address}).status_code == 202
    assert confirm(address, outbox[-1][1]).status_code == 200


def test_unknown_addresses_answer_like_a_wrong_code(invite_only, outbox):
    response = confirm(email(), "123456")
    assert response.status_code == 400 and response.json()["detail"] == "code_invalid"


def test_resend_answers_the_same_for_anyone(invite_only, outbox):
    address = email()
    register(address)
    outbox.clear()
    age_code(address)

    pending = client.post("/v1/auth/resend-verification", json={"email": address})
    unknown = client.post("/v1/auth/resend-verification", json={"email": email()})
    assert pending.status_code == unknown.status_code == 202
    assert pending.json() == unknown.json()
    assert [to for to, _ in outbox] == [address]

    # Pressed again right away: nothing more is sent.
    client.post("/v1/auth/resend-verification", json={"email": address})
    assert len(outbox) == 1


def test_an_expired_code_is_refused(invite_only, outbox):
    address = email()
    register(address)
    age_code(address)
    response = confirm(address, outbox[0][1])
    assert response.status_code == 400 and response.json()["detail"] == "code_expired"


def test_anonymous_accounts_are_refused_and_existing_ones_locked_out(monkeypatch):
    # Created while the server was still open.
    open_account = client.post(
        "/v1/auth/device", json={"device_id": did(), "platform": "android"}
    ).json()

    settings = get_settings()
    monkeypatch.setattr(settings, "invite_code", INVITE)
    monkeypatch.setattr(settings, "require_email_verification", True)

    refused = client.post("/v1/auth/device", json={"device_id": did(), "platform": "android"})
    assert refused.status_code == 403
    assert refused.json()["detail"] == "account_required"

    locked = client.get(
        "/v1/quota/", headers={"Authorization": f"Bearer {open_account['access_token']}"}
    )
    assert locked.status_code == 403
    assert locked.json()["detail"] == "account_required"


def test_a_confirmed_member_uses_the_api(invite_only, outbox):
    address = email()
    register(address)
    tokens = confirm(address, outbox[0][1]).json()["tokens"]
    quota = client.get("/v1/quota/", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert quota.status_code == 200


def test_an_open_server_signs_in_on_register(monkeypatch, outbox):
    settings = get_settings()
    monkeypatch.setattr(settings, "invite_code", "")
    monkeypatch.setattr(settings, "require_email_verification", False)
    response = register(email(), invite=None)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "signed_in"
    assert response.json()["tokens"]["access_token"]
    assert outbox == []


def test_the_email_carries_the_code_in_the_subject_and_body(monkeypatch):
    monkeypatch.setattr(get_settings(), "mail_from", "eu@example.com")
    msg = mail._message("pessoa@example.com", "042917")
    assert msg["Subject"].startswith("042917")
    assert "042917" in msg.get_body(("plain",)).get_content()
    assert "042917" in msg.get_body(("html",)).get_content()


def test_sender_keeps_only_the_address(monkeypatch):
    """MAIL_FROM as a bare address or as "Name <address>" gives the same From."""
    from app.auth import mail
    from app.config import get_settings

    settings = get_settings()
    for value in ("eu@example.com", "Mnemos <eu@example.com>", "Outro Nome <eu@example.com>"):
        monkeypatch.setattr(settings, "mail_from", value)
        assert mail.sender() == "Mnemos <eu@example.com>"
    monkeypatch.setattr(settings, "mail_from", "")
    monkeypatch.setattr(settings, "smtp_user", "conta@example.com")
    assert mail.sender() == "Mnemos <conta@example.com>"


def test_several_codes_each_open_the_door(monkeypatch, outbox):
    settings = get_settings()
    monkeypatch.setattr(settings, "invite_code", f" {INVITE} , Segundo-Convite ,")
    monkeypatch.setattr(settings, "require_email_verification", True)
    monkeypatch.setattr(settings, "smtp_host", "")
    assert settings.invite_only

    assert register(email(), invite=INVITE).status_code == 200
    assert register(email(), invite="segundo-convite").status_code == 200
    refused = register(email(), invite="terceiro")
    assert refused.status_code == 403
    assert refused.json()["detail"] == "invite_invalid"
    # Uma vírgula sozinha não é um código vazio que aceite qualquer coisa.
    assert register(email(), invite="").status_code == 403
