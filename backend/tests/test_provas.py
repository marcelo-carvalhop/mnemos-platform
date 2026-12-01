"""Provas (Enem): importação, objetivo, sessões, correção, cards de erro e
estimativa. Nada aqui sai para a rede: as fontes chegam como texto pronto."""

from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app.account import service as account
from app.auth import service as auth
from app.db import SessionLocal
from app.main import app
from app.models import (
    Card,
    Deck,
    ExamQuestion,
    GoalEstimate,
    QuestionAttempt,
    SisuCourse,
    StudyGoal,
    StudySession,
    User,
)
from app.provas import importers, service, taxonomy

UFMG_ROW = (
    '"340754";"ENGENHARIA CIVIL";"Bacharelado";"Matutino";"200";"CAMPUS PAMPULHA";"Belo Horizonte";"MG";'  # noqa: E501
    '"UNIVERSIDADE FEDERAL DE MINAS GERAIS";"UFMG";"1.00";"1.00";"1.00";"2.00";"1.00";".00";".00";".00";'  # noqa: E501
    '".00";".01";".01";"Ampla concorrência";"100";"730.74";".00";"2025-01-22T02:49:13";'
    '"Candidatos com renda familiar bruta per capita igual ou inferior a 1 salário mínimo (Lei nº 12.711/2012).";'  # noqa: E501
    '"20";"655.10";".00";"2025-01-22T02:49:13"'
)

PLAN = {
    "matematica": [
        ("matematica", "estatistica"),
        ("matematica", "funcoes"),
        ("matematica", "porcentagem-juros"),
    ],
    "natureza": [
        ("fisica", "eletricidade"),
        ("quimica", "estequiometria"),
        ("biologia", "ecologia"),
    ],
    "humanas": [
        ("historia", "era-vargas"),
        ("geografia", "urbanizacao"),
        ("sociologia", "cidadania-direitos"),
    ],
    "linguagens": [
        ("portugues", "interpretacao"),
        ("portugues", "generos-textuais"),
        ("literatura", "literatura-brasileira"),
    ],
}


def uid() -> str:
    return str(uuid.uuid4())


def raw_question(year: int, number: int, discipline: str, answer: str = "C", language=None) -> dict:
    return {
        "year": year,
        "index": number,
        "discipline": discipline,
        "language": language,
        "context": "Um texto-base.\n\n![](https://enem.dev/2023/questions/1/grafico.png)",
        "alternativesIntroduction": f"Qual é a resposta da questão {number}?",
        "correctAlternative": answer,
        "alternatives": [
            {"letter": letter, "text": f"opção {letter}", "file": None} for letter in "ABCDE"
        ],
    }


@pytest.fixture(scope="module", autouse=True)
def content():
    """Cem e poucas questões classificadas e um curso, compartilhados pelo módulo."""
    disciplines = {
        "matematica": "matematica",
        "natureza": "ciencias-natureza",
        "humanas": "ciencias-humanas",
        "linguagens": "linguagens",
    }
    rows = []
    for area, discipline in disciplines.items():
        for i in range(30):
            year = 2019 + i % 5
            q = importers.parse_enem_question(
                raw_question(year, 1000 + i + 40 * list(disciplines).index(area), discipline)
            )
            subject, topic = PLAN[area][i % 3]
            q.update(
                subject=subject,
                topic=topic,
                formats=["dia-a-dia"],
                explanation="Porque sim.",
                trap="B: engana.",
                card_front="Qual a ideia?",
                card_back="A ideia.",
                classified_at=datetime.now(UTC),
            )
            rows.append(q)
    for i in range(4):
        q = importers.parse_enem_question(
            raw_question(2023, 1 + i, "linguagens", language="espanhol" if i % 2 else "ingles")
        )
        rows.append(q)
    with SessionLocal() as session:
        session.execute(delete(QuestionAttempt))
        session.execute(delete(GoalEstimate))
        session.execute(delete(StudySession))
        session.execute(delete(StudyGoal))
        session.execute(delete(ExamQuestion))
        importers.upsert_questions(session, rows)
        courses = importers.parse_sisu_rows(csv.reader(io.StringIO(UFMG_ROW), delimiter=";"), 2025)
        importers.upsert_courses(session, courses)
        session.commit()
    service.clear_profile_cache()
    yield
    service.clear_profile_cache()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def make_token() -> str:
    with SessionLocal() as session:
        pair = auth.register_device(session, device_id=uid(), platform="android", attested=True)
        user_id, _ = auth.verify_access_token(pair.access_token)
        session.execute(update(User).where(User.id == user_id).values(email=f"{uid()}@example.com"))
        session.commit()
    return pair.access_token


@pytest.fixture
def headers() -> dict:
    return {"Authorization": f"Bearer {make_token()}"}


COURSE_ID = "ufmg-campus-pampulha-engenharia-civil-bacharelado-matutino"


def goal_body(**extra) -> dict:
    body = {
        "course_id": COURSE_ID,
        "modality": "ampla",
        "hours_per_week": 6,
        "days": [0, 1, 2, 3, 4],
        "language": "ingles",
        "start_mode": "diagnostic",
    }
    body.update(extra)
    return body


def user_of(headers) -> str:
    return auth.verify_access_token(headers["Authorization"].split()[1])[0]


# --- importação ---------------------------------------------------------------


def test_sisu_row_keeps_weights_and_cutoffs():
    (course,) = importers.parse_sisu_rows(csv.reader(io.StringIO(UFMG_ROW), delimiter=";"), 2025)
    assert course["id"] == COURSE_ID
    assert course["weights"] == {
        "natureza": 1.0,
        "humanas": 1.0,
        "linguagens": 1.0,
        "matematica": 2.0,
        "redacao": 1.0,
    }
    assert course["cutoffs"] == {"ampla": 730.74, "cotas": 655.1}
    assert course["name"] == "Engenharia Civil"
    assert "engenharia civil ufmg" in course["search"]


def test_enem_question_is_parsed_and_rejects_broken_ones():
    q = importers.parse_enem_question(raw_question(2023, 140, "matematica", "E"))
    assert q["id"] == "enem-2023-140"
    assert q["area"] == "matematica" and q["subject"] == "matematica"
    assert q["answer"] == "E"
    # Sem cliente HTTP a imagem não é espelhada: fica a URL original.
    assert "https://enem.dev/2023/questions/1/grafico.png" in q["context"]

    broken = raw_question(2023, 141, "matematica")
    broken["alternatives"] = broken["alternatives"][:4]
    assert importers.parse_enem_question(broken) is None

    lang = importers.parse_enem_question(raw_question(2023, 1, "linguagens", language="ingles"))
    assert lang["id"] == "enem-2023-1-ingles" and lang["subject"] == "ingles"


def test_reimport_keeps_the_classification():
    with SessionLocal() as session:
        q = importers.parse_enem_question(raw_question(2019, 1000, "matematica", "C"))
        importers.upsert_questions(session, [q])
        session.commit()
        stored = session.get(ExamQuestion, "enem-2019-1000")
        assert stored.topic == "estatistica"
        assert stored.explanation == "Porque sim."


def test_course_search_by_words(client, headers):
    r = client.get("/v1/exams/courses", params={"q": "eng civil ufmg"}, headers=headers)
    assert r.status_code == 200
    assert [c["id"] for c in r.json()["courses"]] == [COURSE_ID]
    assert (
        client.get("/v1/exams/courses", params={"q": "medicina usp"}, headers=headers).json()[
            "courses"
        ]
        == []
    )


# --- objetivo e plano ---------------------------------------------------------


def test_without_a_goal_the_tab_asks_for_one(client, headers):
    assert client.get("/v1/exams/home", headers=headers).json()["detail"] == "goal_missing"


def test_goal_rejects_an_unknown_course(client, headers):
    r = client.put("/v1/exams/goal", json=goal_body(course_id="nao-existe"), headers=headers)
    assert r.status_code == 422


def test_goal_plan_and_home(client, headers):
    r = client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    assert r.status_code == 200, r.text
    goal = r.json()
    assert goal["course"]["institution_short"] == "UFMG"
    assert goal["exam_date"] and goal["exam_date_estimated"]

    plan = client.get("/v1/exams/plan", headers=headers).json()
    assert plan["weekly_questions"] == 50
    assert plan["per_day"] == 10
    assert plan["cutoff"] == 730.74
    shares = {s["subject"]: s["share"] for s in plan["subjects"]}
    assert abs(sum(shares.values()) - 100) < 1
    # Matemática tem peso 2 no curso: fica com a maior fatia.
    assert max(shares, key=shares.get) == "matematica"
    # Quem faz inglês não estuda espanhol.
    assert "espanhol" not in shares

    home = client.get("/v1/exams/home", headers=headers).json()
    assert home["today"]["kind"] == "diagnostic"
    assert home["today"]["total"] == 12
    assert home["estimate"]["weighted"] is None


def test_weights_override_moves_the_share(client, headers):
    client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    before = {
        s["subject"]: s["share"]
        for s in client.get("/v1/exams/plan", headers=headers).json()["subjects"]
    }
    r = client.put(
        "/v1/exams/weights", json={"overrides": {"historia": 2.0, "inventada": 3}}, headers=headers
    )
    after = {s["subject"]: s for s in r.json()["subjects"]}
    assert after["historia"]["share"] > before["historia"]
    assert after["historia"]["override"] == 2.0
    assert after["historia"]["suggested"] == pytest.approx(before["historia"], abs=0.2)
    goal = client.get("/v1/exams/goal", headers=headers).json()
    assert goal["adjusted_weights"] == 1


# --- sessões e correção -------------------------------------------------------


def test_diagnostic_flow_creates_cards_from_errors(client, headers):
    client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    s = client.post("/v1/exams/sessions", json={"kind": "diagnostic"}, headers=headers).json()
    assert s["total"] == 12
    areas = [q["area"] for q in s["questions"]]
    assert sorted(set(areas)) == sorted(taxonomy.AREAS) and all(
        areas.count(a) == 3 for a in taxonomy.AREAS
    )
    # A resposta não vai antes de responder.
    assert all(q["result"] is None for q in s["questions"])
    assert "answer" not in s["questions"][0]

    first, second = s["questions"][0], s["questions"][1]
    wrong = client.post(
        f"/v1/exams/sessions/{s['id']}/answers",
        json={"question_id": first["id"], "choice": "A", "elapsed_ms": 90_000},
        headers=headers,
    ).json()
    assert wrong["correct"] is False and wrong["answer"] == "C"
    assert wrong["explanation"] == "Porque sim." and wrong["card_id"]
    again = client.post(
        f"/v1/exams/sessions/{s['id']}/answers",
        json={"question_id": first["id"], "choice": "C"},
        headers=headers,
    ).json()
    assert again["attempt_id"] == wrong["attempt_id"] and again["correct"] is False

    right = client.post(
        f"/v1/exams/sessions/{s['id']}/answers",
        json={"question_id": second["id"], "choice": "c"},
        headers=headers,
    ).json()
    assert right["correct"] is True and right["card_id"] is None

    with SessionLocal() as session:
        card = session.get(Card, wrong["card_id"])
        assert card.front == "Qual a ideia?" and card.back == "A ideia."
        deck = session.get(Deck, card.deck_id)
        assert deck.name == service.ERRORS_DECK_NAME and deck.user_id == user_of(headers)

    # Desfazer e refazer o card.
    r = client.delete(f"/v1/exams/attempts/{wrong['attempt_id']}/card", headers=headers)
    assert r.status_code == 200
    with SessionLocal() as session:
        assert session.get(Card, wrong["card_id"]).deleted_at is not None
    restored = client.post(f"/v1/exams/attempts/{wrong['attempt_id']}/card", headers=headers).json()
    assert restored["card_id"] and restored["card_id"] != wrong["card_id"]

    for q in s["questions"][2:]:
        client.post(
            f"/v1/exams/sessions/{s['id']}/answers",
            json={"question_id": q["id"], "choice": "C"},
            headers=headers,
        )
    result = client.post(f"/v1/exams/sessions/{s['id']}/finish", headers=headers).json()
    assert result["correct"] == 11 and result["total"] == 12
    assert len(result["errors"]) == 1 and result["errors"][0]["card_id"] == restored["card_id"]
    assert {a["area"] for a in result["areas"]} == set(taxonomy.AREAS)

    readiness = client.get("/v1/exams/readiness", headers=headers).json()
    assert readiness["cutoff"] == 730.74
    assert readiness["method"] == "accuracy"
    profile = client.get("/v1/exams/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["pareto_topics"] > 0

    home = client.get("/v1/exams/home", headers=headers).json()
    assert home["goal"]["diagnostic_done"] is True
    assert home["today"]["kind"] == "daily"
    assert home["error_cards"] == 1


def test_daily_session_skips_answered_and_brings_back_old_errors(client, headers):
    client.put("/v1/exams/goal", json=goal_body(start_mode="basic"), headers=headers)
    user_id = user_of(headers)
    with SessionLocal() as session:
        goal = service.require_goal(session, user_id)
        now = datetime.now(UTC)
        three_days_ago = now - timedelta(days=3)
        first = service.start_session(
            session, goal, "topic", topic="estatistica", now=three_days_ago, seed=1
        )
        wrong_id = first.question_ids[0]
        service.answer(session, user_id, uid(), first.id, wrong_id, "A", 1000, now=three_days_ago)
        for qid in first.question_ids[1:]:
            service.answer(session, user_id, uid(), first.id, qid, "C", 1000, now=three_days_ago)
        session.commit()

        # A misturada (como na prova) traz de volta o erro antigo.
        mixed = service.start_session(session, goal, "mixed", now=now, seed=2)
        assert len(mixed.question_ids) == service.per_day(goal)
        assert mixed.reasons[wrong_id] == "retry"
        others = [q for q in mixed.question_ids if q != wrong_id]
        assert not set(others) & set(first.question_ids)
        # A mesma sessão do dia volta enquanto não termina.
        assert service.start_session(session, goal, "daily", now=now).id == mixed.id
        session.commit()


def test_questions_outside_the_session_and_other_people(client, headers):
    client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    s = client.post("/v1/exams/sessions", json={"kind": "diagnostic"}, headers=headers).json()
    r = client.post(
        f"/v1/exams/sessions/{s['id']}/answers",
        json={"question_id": "enem-2099-1", "choice": "A"},
        headers=headers,
    )
    assert r.status_code == 422
    other = {"Authorization": f"Bearer {make_token()}"}
    assert client.get(f"/v1/exams/sessions/{s['id']}", headers=other).status_code == 404
    assert (
        client.post(
            f"/v1/exams/sessions/{s['id']}/answers",
            json={"question_id": s["questions"][0]["id"], "choice": "A"},
            headers=other,
        ).status_code
        == 404
    )


def test_blank_answer_counts_as_wrong_without_a_card_when_disabled(client, headers):
    client.put("/v1/exams/goal", json=goal_body(errors_to_cards=False), headers=headers)
    s = client.post("/v1/exams/sessions", json={"kind": "diagnostic"}, headers=headers).json()
    r = client.post(
        f"/v1/exams/sessions/{s['id']}/answers",
        json={"question_id": s["questions"][0]["id"], "choice": None},
        headers=headers,
    ).json()
    assert r["correct"] is False and r["choice"] is None and r["card_id"] is None


def test_estimate_needs_every_area_and_uses_course_weights():
    t = service.Tally(n=20, correct=20)
    assert (
        service.area_score(t)
        > service.area_score(service.Tally(n=20, correct=10))
        > service.area_score(service.Tally(n=20, correct=2))
    )
    assert 380 < service.area_score(service.Tally(n=40, correct=8)) < 460


def test_patch_goal_changes_one_field(client, headers):
    client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    r = client.patch(
        "/v1/exams/goal", json={"essay_estimate": 760, "days": [5, 6, 6, 9]}, headers=headers
    ).json()
    assert r["essay_estimate"] == 760 and r["days"] == [5, 6] and r["hours_per_week"] == 6


def test_restart_archives_the_goal(client, headers):
    client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    assert client.post("/v1/exams/goal/restart", headers=headers).json() == {"restarted": True}
    assert client.get("/v1/exams/goal", headers=headers).status_code == 404


def test_account_deletion_takes_the_exam_data(client, headers):
    client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    s = client.post("/v1/exams/sessions", json={"kind": "diagnostic"}, headers=headers).json()
    client.post(
        f"/v1/exams/sessions/{s['id']}/answers",
        json={"question_id": s["questions"][0]["id"], "choice": "A"},
        headers=headers,
    )
    client.post(f"/v1/exams/sessions/{s['id']}/finish", headers=headers)
    user_id = user_of(headers)
    with SessionLocal() as session:
        exported = account.export(session, user_id)
        assert exported["study_goals"] and exported["question_attempts"]
        removed = account.delete_account(session, user_id)
        session.commit()
        assert removed["study_goals"] == 1 and removed["question_attempts"] == 1
        assert (
            session.execute(select(StudyGoal).where(StudyGoal.user_id == user_id)).first() is None
        )


# --- detalhes -----------------------------------------------------------------


def test_card_without_classification_stays_within_limits():
    q = ExamQuestion(
        id="x",
        exam="enem",
        year=2020,
        number=150,
        area="matematica",
        alternatives=[{"letter": "C", "text": "15" * 200, "image": None}],
        answer="C",
        stem="Uma pergunta " * 40,
        source="t",
        imported_at=datetime.now(UTC),
    )
    front, back = service.card_for(q)
    assert front.startswith("Enem 2020, questão 150") and len(front) <= 120 and len(back) <= 240


def test_uuid7_shape():
    value = service.uuid7()
    assert re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", value
    )
    assert uuid.UUID(value).version == 7


def test_default_exam_date_is_a_november_sunday():
    d = service.default_exam_date(datetime(2026, 12, 1, tzinfo=UTC))
    assert d.year == 2027 and d.month == 11 and d.weekday() == 6
    assert service.default_exam_date(datetime(2026, 3, 1, tzinfo=UTC)).year == 2026


def test_sisu_courses_table_has_the_seeded_course():
    with SessionLocal() as session:
        assert session.get(SisuCourse, COURSE_ID).cutoffs["ampla"] == 730.74


# --- cursos com vestibular próprio --------------------------------------------


UNIT_ID = "unit-campus-farolandia-medicina-bacharelado-integral"


def test_unit_medicine_is_in_the_catalog_with_the_psum_weights(client, headers):
    with SessionLocal() as session:
        importers.import_extra(session)
        session.commit()
    r = client.get("/v1/exams/courses", params={"q": "medicina unit aracaju"}, headers=headers)
    (course,) = [c for c in r.json()["courses"] if c["id"] == UNIT_ID]
    assert course["admission"] == "vestibular" and "PSUM" in course["admission_note"]
    assert course["cutoffs"] == {}

    client.put("/v1/exams/goal", json=goal_body(course_id=UNIT_ID), headers=headers)
    plan = client.get("/v1/exams/plan", headers=headers).json()
    by_area: dict[str, float] = {}
    for s in plan["subjects"]:
        by_area[s["area"]] = by_area.get(s["area"], 0) + s["share"]
    # Natureza tem peso 4 na 1ª fase do PSUM: fica com perto de metade do plano.
    assert by_area["natureza"] > 40
    assert by_area["natureza"] == max(by_area.values())
    assert plan["cutoff"] is None


def test_zero_weight_counts_as_zero():
    assert service._weight({"redacao": 0.0}, "redacao") == 0.0
    assert service._weight({}, "redacao") == 1.0


# --- estudar um assunto escolhido ---------------------------------------------


def test_daily_session_is_one_topic(client, headers):
    client.put("/v1/exams/goal", json=goal_body(start_mode="basic"), headers=headers)
    home = client.get("/v1/exams/home", headers=headers).json()
    sug = home["suggestion"]
    assert sug and sug["topic"] in taxonomy.TOPICS and sug["count"] >= 3
    assert home["today"]["topic"] == sug["topic"]
    s = client.post("/v1/exams/sessions", json={"kind": "daily"}, headers=headers).json()
    assert {q["topic"] for q in s["questions"]} == {sug["topic"]}
    # Enquanto não termina, a mesma sessão volta.
    again = client.post("/v1/exams/sessions", json={"kind": "daily"}, headers=headers).json()
    assert again["id"] == s["id"]


def test_custom_session_by_chosen_topics(client, headers):
    client.put("/v1/exams/goal", json=goal_body(start_mode="basic"), headers=headers)
    catalog = client.get("/v1/exams/topics", headers=headers).json()
    assert catalog["ready"] is True
    natureza = next(a for a in catalog["areas"] if a["area"] == "natureza")
    bio = next(s for s in natureza["subjects"] if s["subject"] == "biologia")
    assert bio["topics"][0]["topic"] == "ecologia" and bio["topics"][0]["available"] == 10

    body = {"kind": "custom", "topics": ["ecologia", "eletricidade"], "count": 5, "order": "recent"}
    s = client.post("/v1/exams/sessions", json=body, headers=headers).json()
    assert s["total"] == 5
    assert {q["topic"] for q in s["questions"]} <= {"ecologia", "eletricidade"}
    years = [q["year"] for q in s["questions"]]
    assert years == sorted(years, reverse=True)

    first = s["questions"][0]
    client.post(
        f"/v1/exams/sessions/{s['id']}/answers",
        json={"question_id": first["id"], "choice": "A"},
        headers=headers,
    )
    for q in s["questions"][1:]:
        client.post(
            f"/v1/exams/sessions/{s['id']}/answers",
            json={"question_id": q["id"], "choice": "C"},
            headers=headers,
        )
    result = client.post(f"/v1/exams/sessions/{s['id']}/finish", headers=headers).json()
    progress = {t["topic"]: t for t in result["topics"]}
    assert sum(t["total"] for t in progress.values()) == 5
    assert all(t["before"] is None for t in progress.values())
    # A próxima sugestão evita o que acabou de estudar.
    assert result["next"] is None or result["next"]["topic"] not in progress

    # Pedindo de novo com as erradas, a errada volta.
    s2 = client.post(
        "/v1/exams/sessions",
        json={"kind": "custom", "topics": [first["topic"]], "count": 10, "include_wrong": True},
        headers=headers,
    ).json()
    assert first["id"] in [q["id"] for q in s2["questions"]]
    assert next(q for q in s2["questions"] if q["id"] == first["id"])["reason"] == "retry"


def test_custom_session_rejects_unknown_topics(client, headers):
    client.put("/v1/exams/goal", json=goal_body(), headers=headers)
    r = client.post(
        "/v1/exams/sessions", json={"kind": "custom", "topics": ["inventado"]}, headers=headers
    )
    assert r.status_code == 422


def test_classify_apply_file(tmp_path):
    import json as _json

    from app.provas import classify

    with SessionLocal() as session:
        q = importers.parse_enem_question(raw_question(2018, 77, "ciencias-natureza"))
        importers.upsert_questions(session, [q])
        session.commit()
        f = tmp_path / "r.json"
        f.write_text(
            _json.dumps(
                {
                    "results": [
                        {
                            "id": "enem-2018-77",
                            "subject": "biologia",
                            "topic": "evolucao",
                            "formats": ["dia-a-dia"],
                            "explanation": "x",
                            "trap": "B: y",
                            "card_front": "f",
                            "card_back": "b",
                            "valid": True,
                            "issue": "",
                        },
                        {"id": "nao-existe"},
                    ]
                }
            )
        )
        stats = classify.apply_file(session, str(f))
        assert stats == {"ok": 1, "missing": 1, "flagged": 0}
        stored = session.get(ExamQuestion, "enem-2018-77")
        assert stored.topic == "evolucao" and stored.classified_at is not None
        session.delete(stored)
        session.commit()
    service.clear_profile_cache()


# --- prova própria (PSUM da Unit) ---------------------------------------------


def _psum_rows(n: int = 12) -> list[dict]:
    rows = []
    for i in range(1, n + 1):
        area, subject, topic = (
            ("natureza", "biologia", "ecologia")
            if i % 2
            else ("matematica", "matematica", "funcoes")
        )
        rows.append(
            {
                "id": f"unit-psum-2024-2-{i}",
                "exam": "psum",
                "year": 2024,
                "number": i,
                "area": area,
                "subject": subject,
                "topic": topic,
                "formats": ["conceito-direto"],
                "context": "Texto.",
                "stem": f"Pergunta {i}?",
                "alternatives": [
                    {"letter": letter, "text": f"op {letter}", "image": None} for letter in "ABCDE"
                ],
                "answer": "B",
                "explanation": "Porque.",
                "trap": "A: engana.",
                "card_front": "Ideia?",
                "card_back": "Ideia.",
                "source": "unit.br",
            }
        )
    return rows


def test_unit_goal_uses_psum_first_and_fills_with_enem(client, headers):
    with SessionLocal() as session:
        importers.import_extra(session)
        importers.import_prepared(session, _psum_rows())
        session.commit()
    service.clear_profile_cache()
    goal = client.put(
        "/v1/exams/goal", json=goal_body(course_id=UNIT_ID, start_mode="basic"), headers=headers
    ).json()
    assert goal["exam"] == "psum" and goal["exam_name"] == "Unit Medicina"

    profile = client.get("/v1/exams/profile", headers=headers).json()
    assert profile["exam_name"] == "Unit Medicina" and profile["window"] == 1

    s = client.post(
        "/v1/exams/sessions",
        json={"kind": "custom", "topics": ["ecologia"], "count": 10},
        headers=headers,
    ).json()
    labels = [q["source_label"] for q in s["questions"]]
    own = [q for q in s["questions"] if q["id"].startswith("unit-psum")]
    # A Unit pesa 4 vezes mais: quase todas as 6 de ecologia dela entram, e o Enem completa.
    assert len(own) >= 4
    assert own[0]["source_label"].startswith("Unit Medicina 2024.2 · questão")
    assert any(label.startswith("Enem") for label in labels)

    with SessionLocal() as session:
        session.execute(
            delete(QuestionAttempt).where(QuestionAttempt.question_id.like("unit-psum-%"))
        )
        session.execute(delete(ExamQuestion).where(ExamQuestion.exam == "psum"))
        session.commit()
    service.clear_profile_cache()


def test_source_label():
    assert taxonomy.source_label("enem", 2023, 140) == "Enem 2023 · questão 140"
    assert (
        taxonomy.source_label("psum", 2026, 7, "unit-psum-2026-1-7")
        == "Unit Medicina 2026.1 · questão 7"
    )


def test_psum_editions_count_semesters():
    assert service.edition("psum", "unit-psum-2024-2-12", 2024) == "2024-2"
    assert service.edition("enem", "enem-2023-140", 2023) == "2023"


def test_psum_exam_date_is_end_of_may_or_october():
    assert (
        service.default_exam_date(datetime(2026, 12, 1, tzinfo=UTC), "psum").isoformat()
        == "2027-05-30"
    )
    assert (
        service.default_exam_date(datetime(2026, 7, 1, tzinfo=UTC), "psum").isoformat()
        == "2026-10-18"
    )


def test_unit_diagnostic_follows_the_psum_and_grades_in_points(client, headers):
    with SessionLocal() as session:
        importers.import_extra(session)
        rows = _psum_rows(40)
        for r in rows:  # quatro áreas, como numa prova
            r["area"] = ["natureza", "linguagens", "humanas", "matematica"][r["number"] % 4]
            r["subject"], r["topic"] = {
                "natureza": ("biologia", "ecologia"),
                "linguagens": ("portugues", "interpretacao"),
                "humanas": ("historia", "era-vargas"),
                "matematica": ("matematica", "funcoes"),
            }[r["area"]]
        importers.import_prepared(session, rows)
        session.commit()
    service.clear_profile_cache()
    goal = client.put("/v1/exams/goal", json=goal_body(course_id=UNIT_ID), headers=headers).json()
    assert goal["exam_date"] == service.default_exam_date(exam="psum").isoformat()

    home = client.get("/v1/exams/home", headers=headers).json()
    assert home["today"]["kind"] == "diagnostic" and "PSUM" in home["today"]["why"]
    assert home["estimate"]["method"] == "points" and home["estimate"]["max"] == 106

    s = client.post("/v1/exams/sessions", json={"kind": "diagnostic"}, headers=headers).json()
    areas = [q["area"] for q in s["questions"]]
    assert areas.count("natureza") == 6 and areas.count("matematica") == 1 and len(areas) == 12
    assert all(q["id"].startswith("unit-psum") for q in s["questions"])

    with SessionLocal() as session:
        session.execute(
            delete(QuestionAttempt).where(QuestionAttempt.question_id.like("unit-psum-%"))
        )
        session.execute(delete(StudySession).where(StudySession.goal_id == goal["id"]))
        session.execute(delete(ExamQuestion).where(ExamQuestion.exam == "psum"))
        session.commit()
    service.clear_profile_cache()


def test_review_can_bring_a_question_back():
    from app.provas import classify

    q = ExamQuestion(
        id="r",
        exam="enem",
        year=2020,
        number=1,
        area="matematica",
        alternatives=[],
        answer="A",
        source="t",
        imported_at=datetime.now(UTC),
    )
    classify.apply_result(
        q, {"subject": "matematica", "topic": "funcoes", "valid": False, "issue": "x"}
    )
    assert q.active is False
    classify.apply_result(
        q, {"subject": "matematica", "topic": "funcoes", "valid": True, "reactivate": True}
    )
    assert q.active is True
