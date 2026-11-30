"""Carteira de IA: os créditos do mês, gasto do plano antes do comprado, reserva e
devolução nas gerações, 1 crédito por pergunta no chat."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth import service as auth
from app.config import get_settings
from app.credits import service as credits
from app.db import SessionLocal
from app.generation import service as generation
from app.generation.service import GeneratedCards
from app.main import app
from app.models import Deck, User
from app.sync import service as sync

client = TestClient(app)
NOW = datetime(2026, 11, 20, 15, tzinfo=UTC)


@pytest.fixture(autouse=True)
def beta(monkeypatch):
    monkeypatch.setattr(get_settings(), "beta_unlimited_generation", True)


def member() -> tuple[str, dict]:
    with SessionLocal() as session:
        pair = auth.register_device(
            session, device_id=str(uuid.uuid4()), platform="android", attested=True
        )
        user_id, _ = auth.verify_access_token(pair.access_token)
        session.get(User, user_id).email = f"{uuid.uuid4().hex[:10]}@example.com"
        sync.push(
            session,
            user_id,
            "decks",
            [
                {
                    "id": str(uuid.uuid4()),
                    "name": "Inglês",
                    "updated_at": NOW,
                    "device_id": str(uuid.uuid4()),
                    "origin": "own",
                    "version": 1,
                }
            ],
        )
        session.commit()
    return user_id, {"Authorization": f"Bearer {pair.access_token}"}


def deck_of(user_id: str) -> str:
    with SessionLocal() as session:
        return session.execute(select(Deck.id).where(Deck.user_id == user_id)).scalar_one()


def cards(n: int) -> GeneratedCards:
    return GeneratedCards(
        status="ok",
        cards=[{"front": f"Pergunta {i}?", "back": f"Resposta {i}.", "tags": []} for i in range(n)],
        tokens_in=1,
        tokens_out=1,
        cache_read=0,
        cache_write=0,
    )


def test_a_new_month_starts_with_the_plan_credits():
    user_id, headers = member()
    body = client.get("/v1/credits", headers=headers).json()
    assert body["has_plan"] is True
    assert (body["plan_total"], body["plan_left"], body["extra_left"]) == (
        credits.PLAN_MONTHLY,
        credits.PLAN_MONTHLY,
        0,
    )
    assert body["costs"] == {"per_card": 1, "per_page": 2, "per_question": 1}
    assert {p["product"] for p in body["packs"]} == {"pack_200", "pack_500"}


def test_a_generation_reserves_then_charges_what_came_out():
    user_id, _ = member()
    with SessionLocal() as session:
        job = generation.enqueue(
            session,
            user_id,
            source_type="topic",
            target_deck_id=deck_of(user_id),
            requested_count=12,
            topic="Phrasal verbs",
            now=NOW,
        )
        session.commit()
        assert (
            credits.wallet(session, user_id, NOW).plan_left == credits.PLAN_MONTHLY - 12
        )  # 12 reservados
        generation.complete(session, job.id, cards(9), now=NOW)
        session.commit()
        assert credits.wallet(session, user_id, NOW).plan_left == credits.PLAN_MONTHLY - 9


def test_a_failed_generation_costs_nothing():
    user_id, _ = member()
    with SessionLocal() as session:
        job = generation.enqueue(
            session,
            user_id,
            source_type="pdf",
            target_deck_id=deck_of(user_id),
            requested_count=20,
            upload_key="uploads/x/y",
            now=NOW,
        )
        session.commit()
        assert (
            credits.wallet(session, user_id, NOW).plan_left
            == credits.PLAN_MONTHLY - 20 - 100 * credits.CREDITS_PER_PAGE
        )
        generation.fail(session, job.id, "material_insufficient", now=NOW)
        session.commit()
        assert credits.wallet(session, user_id, NOW).plan_left == credits.PLAN_MONTHLY


def test_pdf_pages_cost_two_credits_each():
    user_id, _ = member()
    with SessionLocal() as session:
        job = generation.enqueue(
            session,
            user_id,
            source_type="pdf",
            target_deck_id=deck_of(user_id),
            requested_count=12,
            upload_key="uploads/x/y",
            now=NOW,
        )
        generation.note_pages(session, job.id, 23)
        generation.complete(session, job.id, cards(12), now=NOW)
        session.commit()
        assert credits.wallet(session, user_id, NOW).plan_left == credits.PLAN_MONTHLY - 12 - 23 * 2


def test_spends_the_plan_first_then_bought_credits_and_pauses_when_empty():
    user_id, _ = member()
    with SessionLocal() as session:
        credits.grant_extra(session, user_id, 200, ref="pay-1", note="+200", at=NOW)
        big = credits.PLAN_MONTHLY + 150
        credits.hold(session, user_id, big, kind="generation", ref="big", note="x", at=NOW)
        credits.settle(session, user_id, "big", big, at=NOW)
        session.commit()
        w = credits.wallet(session, user_id, NOW)
        assert (w.plan_left, w.extra_left, w.total_left) == (0, 50, 50)
        with pytest.raises(credits.CreditsExhausted):
            credits.hold(session, user_id, 60, kind="generation", ref="too-big", note="x", at=NOW)
        # O mesmo pagamento avisado de novo não credita duas vezes.
        assert credits.grant_extra(session, user_id, 200, ref="pay-1", note="+200", at=NOW) is False


def test_the_plan_renews_on_the_first_bought_credits_stay():
    user_id, _ = member()
    with SessionLocal() as session:
        credits.grant_extra(session, user_id, 100, ref="pay-2", note="+100", at=NOW)
        used = credits.PLAN_MONTHLY + 50
        credits.hold(session, user_id, used, kind="generation", ref="r", note="x", at=NOW)
        credits.settle(session, user_id, "r", used, at=NOW)
        session.commit()
        next_month = datetime(2026, 12, 1, 12, tzinfo=UTC)
        w = credits.wallet(session, user_id, next_month)
        assert (w.plan_left, w.extra_left) == (credits.PLAN_MONTHLY, 50)


def test_cards_beyond_the_balance_are_free_but_reading_a_pdf_needs_credits():
    """Quem assina não fica travado no meio: 12 cards com 5 créditos geram, e
    só os 5 são cobrados. A leitura de um PDF (a parte cara) precisa de saldo."""
    user_id, headers = member()
    with SessionLocal() as session:
        credits.hold(
            session,
            user_id,
            credits.PLAN_MONTHLY - 5,
            kind="generation",
            ref="quase-tudo",
            note="x",
        )
        session.commit()
    topic = {
        "source_type": "topic",
        "target_deck_id": deck_of(user_id),
        "topic": "Inglês",
        "requested_count": 12,
    }
    assert client.post("/v1/generation/jobs", headers=headers, json=topic).status_code == 202
    wallet = client.get("/v1/credits", headers=headers).json()
    assert wallet["total_left"] == 0

    # Sem saldo nenhum, ainda gera de um assunto...
    assert client.post("/v1/generation/jobs", headers=headers, json=topic).status_code == 202
    # ...mas não lê um PDF (outra conta, também sem saldo).
    user_id, headers = member()
    with SessionLocal() as session:
        credits.hold(
            session, user_id, credits.PLAN_MONTHLY, kind="generation", ref="tudo", note="x"
        )
        session.commit()
    topic = {**topic, "target_deck_id": deck_of(user_id)}
    pdf = {**topic, "source_type": "pdf", "upload_key": f"uploads/{user_id}/x.pdf", "topic": None}
    r = client.post("/v1/generation/jobs", headers=headers, json=pdf)
    assert r.status_code == 402
    assert r.json()["detail"]["code"] == "ai_credits_exhausted"
