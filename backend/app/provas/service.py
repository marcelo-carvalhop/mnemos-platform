"""Provas: objetivo, plano, sessões, correção e estimativa.

Tudo aqui deriva de duas coisas: o que a prova cobra (as questões importadas e
classificadas) e o que a pessoa respondeu (`question_attempts`). Nada é
guardado "pronto" além da sessão escolhida e da estimativa do dia — o plano é
recalculado a cada chamada, e por isso um peso ajustado ou uma questão nova
classificada valem na próxima sessão sem migração de dados.
"""

from __future__ import annotations

import math
import os
import random
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import regex
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.contract import BACK_MAX_GRAPHEMES, FRONT_MAX_GRAPHEMES
from app.models import (
    Card,
    Deck,
    ExamQuestion,
    GoalEstimate,
    QuestionAttempt,
    SisuCourse,
    StudyGoal,
    StudySession,
)
from app.provas import taxonomy
from app.provas.importers import normalize

TZ = ZoneInfo("America/Sao_Paulo")
AREAS = tuple(taxonomy.AREAS)
ERRORS_DECK_NAME = "Erros · Enem"


def errors_deck_name(exam: str) -> str:
    """O baralho dos erros leva o nome da prova: "Erros · Unit Medicina"."""
    return f"Erros · {taxonomy.EXAMS.get(exam, 'Enem')}"


# Questões por semana para cada carga. Uma questão do Enem leva uns 3 min e
# a correção mais uns 2; o resto do tempo é a revisão dos cards.
WEEKLY_BY_HOURS = {3: 25, 6: 50, 10: 85, 15: 130}
DIAGNOSTIC_PER_AREA = 3
TOPIC_SESSION = 8
RETRY_SESSION = 10
# Um erro volta para refazer depois de dois dias, não no dia seguinte: refazer
# de cabeça fresca mede se aprendeu, não se lembra da letra.
RETRY_AFTER = timedelta(days=2)
MIN_FOR_ESTIMATE = 5
# Com acerto marcado como domínio a partir de 3 respostas e 70%.
MASTERY_MIN, MASTERY_ACC = 3, 0.7


class GoalMissing(Exception):
    pass


class UnknownCourse(Exception):
    pass


class SessionNotFound(Exception):
    pass


class QuestionNotInSession(Exception):
    pass


def uuid7() -> str:
    """UUIDv7 (tempo + aleatório), como os ids que os clientes geram."""
    ms = int(time.time() * 1000)
    rand = int.from_bytes(os.urandom(10), "big")
    value = (
        (ms << 80)
        | (0x7 << 76)
        | ((rand >> 68) & 0xFFF) << 64
        | (0b10 << 62)
        | (rand & ((1 << 62) - 1))
    )
    h = f"{value:032x}"
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def today(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(TZ).date()


def _sunday_on_or_after(d: date) -> date:
    return d + timedelta(days=(6 - d.weekday()) % 7)


def default_exam_date(now: datetime | None = None, exam: str = "enem") -> date:
    """A data prevista até sair o edital.

    Enem: o primeiro domingo de novembro. PSUM da Unit: duas provas por ano,
    no fim de maio (31/05/2026, 01/06/2025) e em outubro (18/10/2026,
    26/10/2025) — o próximo domingo a partir de 28/05 ou de 18/10.
    """
    d = today(now)
    if exam == "psum":
        options = []
        for year in (d.year, d.year + 1):
            options += [
                _sunday_on_or_after(date(year, 5, 28)),
                _sunday_on_or_after(date(year, 10, 18)),
            ]
        return min(o for o in options if o > d)
    year = d.year if d < date(d.year, 11, 1) else d.year + 1
    return _sunday_on_or_after(date(year, 11, 1))


def weekly_questions(hours: int) -> int:
    keys = sorted(WEEKLY_BY_HOURS)
    if hours <= keys[0]:
        return WEEKLY_BY_HOURS[keys[0]]
    for lo, hi in zip(keys, keys[1:], strict=False):
        if hours <= hi:
            a, b = WEEKLY_BY_HOURS[lo], WEEKLY_BY_HOURS[hi]
            return round(a + (b - a) * (hours - lo) / (hi - lo))
    return WEEKLY_BY_HOURS[keys[-1]]


def per_day(goal: StudyGoal) -> int:
    days = max(1, len(goal.days or []))
    return max(5, math.ceil(weekly_questions(goal.hours_per_week) / days))


# ---------------------------------------------------------------- perfil da prova


@dataclass
class ExamProfile:
    total: int
    years: list[int]
    area_count: dict[str, int]
    subject_count: dict[str, int]
    topic_count: dict[str, int]
    # Em quantas das últimas 10 edições o assunto apareceu.
    topic_presence: dict[str, int]
    format_count: dict[str, int]
    classified: int
    # Edições ("2023" no Enem; "2023-1", "2023-2" no PSUM), em ordem.
    editions: list = field(default_factory=list)
    # Variação da fatia do assunto/formato: últimas 3 edições contra as anteriores.
    topic_trend: dict[str, float] = field(default_factory=dict)
    format_trend: dict[str, float] = field(default_factory=dict)

    @property
    def window(self) -> int:
        """Quantas edições contam na presença (até 10)."""
        return min(10, len(self.editions or self.years)) or 10

    def pareto(self, share: float = 0.6) -> tuple[int, int, float]:
        """(n assuntos que somam `share` das questões classificadas, total de
        assuntos que aparecem, fatia exata alcançada)."""
        ordered = sorted(self.topic_count.values(), reverse=True)
        total = sum(ordered)
        if not total:
            return 0, 0, 0.0
        acc = 0
        for i, c in enumerate(ordered, 1):
            acc += c
            if acc / total >= share:
                return i, len(ordered), acc / total
        return len(ordered), len(ordered), 1.0


def edition(exam: str, qid: str, year: int) -> str:
    """A edição de uma questão: o ano no Enem; ano e semestre no PSUM
    (o id é "unit-psum-2024-2-12")."""
    if exam == "psum":
        parts = qid.split("-")
        if len(parts) > 3 and parts[3].isdigit():
            return f"{year}-{parts[3]}"
    return str(year)


_PROFILE_CACHE: dict[str, tuple[float, ExamProfile]] = {}
_PROFILE_TTL = 600.0


def exam_profile(session: Session, exam: str = "enem", *, fresh: bool = False) -> ExamProfile:
    hit = _PROFILE_CACHE.get(exam)
    if hit and not fresh and time.monotonic() - hit[0] < _PROFILE_TTL:
        return hit[1]

    rows = session.execute(
        select(
            ExamQuestion.id,
            ExamQuestion.year,
            ExamQuestion.area,
            ExamQuestion.subject,
            ExamQuestion.topic,
            ExamQuestion.formats,
            ExamQuestion.language,
        ).where(
            ExamQuestion.exam == exam,
            ExamQuestion.active.is_(True),
            ExamQuestion.origin == "official",
        )
    ).all()
    years = sorted({r.year for r in rows})
    eds = sorted({edition(exam, r.id, r.year) for r in rows})
    recent = set(eds[-10:])
    last3 = set(eds[-3:])
    area, subject, topic, fmt = Counter(), Counter(), Counter(), Counter()
    presence: dict[str, set[int]] = defaultdict(set)
    t_recent, t_old, f_recent, f_old = Counter(), Counter(), Counter(), Counter()
    n_recent = n_old = 0
    classified = 0
    for r in rows:
        # A língua estrangeira conta uma vez: inglês e espanhol são a mesma
        # vaga na prova, e somar as duas dobraria o peso dela.
        if r.language == "espanhol":
            continue
        area[r.area] += 1
        if r.subject:
            subject[r.subject] += 1
        ed = edition(exam, r.id, r.year)
        is_recent = ed in last3
        n_recent += is_recent
        n_old += not is_recent
        if r.topic:
            classified += 1
            topic[r.topic] += 1
            if ed in recent:
                presence[r.topic].add(ed)
            (t_recent if is_recent else t_old)[r.topic] += 1
        for f in r.formats or []:
            fmt[f] += 1
            (f_recent if is_recent else f_old)[f] += 1

    def trend(recent_c: Counter, old_c: Counter) -> dict[str, float]:
        out = {}
        for k in set(recent_c) | set(old_c):
            a = recent_c[k] / n_recent if n_recent else 0
            b = old_c[k] / n_old if n_old else 0
            out[k] = round((a - b) * 100, 1)
        return out

    profile = ExamProfile(
        total=sum(area.values()),
        years=years,
        editions=eds,
        area_count=dict(area),
        subject_count=dict(subject),
        topic_count=dict(topic),
        topic_presence={k: len(v) for k, v in presence.items()},
        format_count=dict(fmt),
        classified=classified,
        topic_trend=trend(t_recent, t_old),
        format_trend=trend(f_recent, f_old),
    )
    _PROFILE_CACHE[exam] = (time.monotonic(), profile)
    return profile


def clear_profile_cache() -> None:
    _PROFILE_CACHE.clear()


# Quando as questões ainda não têm matéria (antes da classificação), a fatia
# de cada matéria dentro da área vem desta tabela, de uma contagem das provas
# de 2015 a 2023. Substituída pela contagem real assim que houver.
_FALLBACK_SUBJECT_SHARE = {
    "linguagens": {
        "portugues": 0.67,
        "literatura": 0.13,
        "artes": 0.07,
        "educacao-fisica": 0.02,
        "ingles": 0.11,
    },
    "humanas": {"historia": 0.42, "geografia": 0.36, "filosofia": 0.11, "sociologia": 0.11},
    "natureza": {"fisica": 0.33, "quimica": 0.34, "biologia": 0.33},
    "matematica": {"matematica": 1.0},
}


# ---------------------------------------------------------------- desempenho


@dataclass
class Tally:
    n: int = 0
    correct: int = 0

    @property
    def acc(self) -> float:
        return self.correct / self.n if self.n else 0.0

    def smoothed(self, prior: float = 0.5, k: float = 6.0) -> float:
        return (self.correct + prior * k) / (self.n + k)


def performance(session: Session, goal: StudyGoal) -> dict[str, dict[str, Tally]]:
    """Acerto por área, matéria e assunto. Só a última resposta de cada
    questão conta: refazer e acertar substitui o erro."""
    latest = (
        select(
            QuestionAttempt.question_id,
            QuestionAttempt.correct,
            func.row_number()
            .over(
                partition_by=QuestionAttempt.question_id,
                order_by=QuestionAttempt.answered_at.desc(),
            )
            .label("rn"),
        )
        .where(QuestionAttempt.goal_id == goal.id)
        .subquery()
    )
    rows = session.execute(
        select(ExamQuestion.area, ExamQuestion.subject, ExamQuestion.topic, latest.c.correct)
        .join(latest, latest.c.question_id == ExamQuestion.id)
        .where(latest.c.rn == 1)
    ).all()
    out: dict[str, dict[str, Tally]] = {
        "area": defaultdict(Tally),
        "subject": defaultdict(Tally),
        "topic": defaultdict(Tally),
    }
    for r in rows:
        for kind, key in (("area", r.area), ("subject", r.subject), ("topic", r.topic)):
            if key:
                t = out[kind][key]
                t.n += 1
                t.correct += bool(r.correct)
    return out


# ---------------------------------------------------------------- pesos


def course_of(session: Session, goal: StudyGoal) -> SisuCourse | None:
    return session.get(SisuCourse, goal.course_id) if goal.course_id else None


def _area_weights(course: SisuCourse | None) -> dict[str, float]:
    w = (course.weights if course else None) or {}
    return {a: _weight(w, a) for a in AREAS}


def _weight(weights: dict, key: str) -> float:
    """O peso do curso; sem o dado, 1. Peso zero vale zero (a redação de um
    vestibular que não a soma na 1ª fase)."""
    value = weights.get(key)
    return 1.0 if value is None else float(value)


_SELF = {"fraco": 1.3, "ok": 1.0, "forte": 0.75}


def subject_weights(session: Session, goal: StudyGoal, perf: dict | None = None) -> list[dict]:
    """A fatia de cada matéria no plano: quanto cai × peso do curso no Sisu ×
    quanto a pessoa erra × o ajuste dela. `suggested` é sem o ajuste."""
    profile = exam_profile(session, goal.exam)
    perf = perf if perf is not None else performance(session, goal)
    area_w = _area_weights(course_of(session, goal))
    other_lang = "espanhol" if goal.language == "ingles" else "ingles"

    raw: dict[str, float] = {}
    for area in AREAS:
        area_share = (profile.area_count.get(area, 0) / profile.total) if profile.total else 0.25
        counts = {
            s: c
            for s, c in profile.subject_count.items()
            if taxonomy.subject_area(s) == area and s != other_lang
        }
        total = sum(counts.values())
        # Sem matérias classificadas o bastante na área, usa a tabela.
        if total < 20:
            shares = dict(_FALLBACK_SUBJECT_SHARE[area])
            if area == "linguagens":
                shares[goal.language] = shares.pop("ingles")
        else:
            shares = {s: c / total for s, c in counts.items()}
        for s, share in shares.items():
            t = perf["subject"].get(s) or perf["area"].get(area) or Tally()
            if t.n >= MIN_FOR_ESTIMATE:
                weakness = 0.6 + (1 - t.smoothed())
            else:
                weakness = _SELF.get((goal.self_levels or {}).get(area, "ok"), 1.0)
            raw[s] = area_share * share * area_w[area] * weakness

    total_raw = sum(raw.values()) or 1.0
    overrides = goal.weight_overrides or {}
    adjusted = {s: v * float(overrides.get(s, 1.0)) for s, v in raw.items()}
    total_adj = sum(adjusted.values()) or 1.0
    out = []
    for s in sorted(raw, key=lambda k: -raw[k]):
        out.append(
            {
                "subject": s,
                "name": taxonomy.subject_name(s),
                "area": taxonomy.subject_area(s),
                "suggested": round(100 * raw[s] / total_raw, 1),
                "share": round(100 * adjusted[s] / total_adj, 1),
                "override": float(overrides.get(s, 1.0)),
            }
        )
    return out


# ---------------------------------------------------------------- objetivo


def active_goal(session: Session, user_id: str) -> StudyGoal | None:
    return session.execute(
        select(StudyGoal)
        .where(StudyGoal.user_id == user_id, StudyGoal.archived_at.is_(None))
        .order_by(StudyGoal.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def require_goal(session: Session, user_id: str) -> StudyGoal:
    goal = active_goal(session, user_id)
    if goal is None:
        raise GoalMissing
    return goal


_GOAL_FIELDS = (
    "course_id",
    "second_course_id",
    "modality",
    "exam_date",
    "hours_per_week",
    "days",
    "language",
    "prior_score",
    "start_mode",
    "self_levels",
    "essay_estimate",
    "errors_to_cards",
    "reminder",
)


def save_goal(
    session: Session, user_id: str, values: dict, *, now: datetime | None = None
) -> StudyGoal:
    now = now or datetime.now(UTC)
    for key in ("course_id", "second_course_id"):
        cid = values.get(key)
        if cid and session.get(SisuCourse, cid) is None:
            raise UnknownCourse(cid)
    goal = active_goal(session, user_id)
    if goal is None:
        goal = StudyGoal(
            id=uuid7(),
            user_id=user_id,
            exam="enem",
            days=[0, 1, 2, 3, 4],
            self_levels={},
            weight_overrides={},
            created_at=now,
            updated_at=now,
        )
        session.add(goal)
    for key in _GOAL_FIELDS:
        if key in values:
            setattr(goal, key, values[key])
    course = session.get(SisuCourse, goal.course_id) if goal.course_id else None
    old_exam = goal.exam or "enem"
    goal.exam = (course.exam if course and course.exam else None) or "enem"
    # Trocou de prova e a data era a prevista da anterior: passa a ser a
    # prevista da nova (o Enem em novembro não serve para quem faz o PSUM).
    if goal.exam_date is None or (
        goal.exam != old_exam and goal.exam_date == default_exam_date(goal.created_at, old_exam)
    ):
        goal.exam_date = default_exam_date(now, goal.exam)
    goal.updated_at = now
    session.flush()
    return goal


def set_overrides(
    session: Session, goal: StudyGoal, overrides: dict[str, float], *, now: datetime | None = None
) -> None:
    clean = {}
    for s, v in overrides.items():
        if s in taxonomy.SUBJECTS and v is not None:
            v = max(0.0, min(4.0, float(v)))
            if abs(v - 1.0) > 1e-6:
                clean[s] = round(v, 3)
    goal.weight_overrides = clean
    goal.updated_at = now or datetime.now(UTC)
    session.flush()


def restart_goal(session: Session, goal: StudyGoal, *, now: datetime | None = None) -> None:
    """ "Recomeçar do zero": arquiva o objetivo. As respostas ficam com ele
    (são o histórico da pessoa e saem na exportação), mas o plano novo começa
    sem elas."""
    goal.archived_at = now or datetime.now(UTC)
    session.flush()


def search_courses(session: Session, query: str, limit: int = 8) -> list[SisuCourse]:
    """Busca por palavras: todas precisam aparecer. Sinônimos comuns
    ("eng" → "engenharia", "bh" → "belo horizonte") ajudam quem digita rápido."""
    words = [w for w in normalize(query).replace(",", " ").split() if len(w) >= 2]
    expand = {
        "eng": "engenharia",
        "bh": "belo horizonte",
        "sp": "sao paulo",
        "rj": "rio de janeiro",
        "med": "medicina",
        "adm": "administracao",
    }
    stop = {
        "de",
        "da",
        "do",
        "em",
        "na",
        "no",
        "pela",
        "pelo",
        "com",
        "e",
        "a",
        "o",
        "quero",
        "fazer",
        "curso",
        "nota",
        "enem",
        "sisu",
        "para",
        "pra",
    }
    words = [expand.get(w, w) for w in words if w not in stop]
    if not words:
        return []
    stmt = select(SisuCourse)
    for w in words[:6]:
        stmt = stmt.where(SisuCourse.search.like(f"%{w}%"))
    # Mais vagas primeiro: o campus principal costuma ser o que a pessoa quer.
    return list(
        session.execute(
            stmt.order_by(SisuCourse.seats.desc(), SisuCourse.name).limit(limit)
        ).scalars()
    )


# ---------------------------------------------------------------- sessões


def _answered_ids(session: Session, goal: StudyGoal) -> set[str]:
    return set(
        session.execute(
            select(QuestionAttempt.question_id).where(QuestionAttempt.goal_id == goal.id)
        ).scalars()
    )


def retry_pool(
    session: Session, goal: StudyGoal, now: datetime, *, ignore_wait: bool = False
) -> list[str]:
    """Questões cuja última resposta foi errada, há pelo menos dois dias."""
    latest = (
        select(
            QuestionAttempt.question_id,
            QuestionAttempt.correct,
            QuestionAttempt.answered_at,
            func.row_number()
            .over(
                partition_by=QuestionAttempt.question_id,
                order_by=QuestionAttempt.answered_at.desc(),
            )
            .label("rn"),
        )
        .where(QuestionAttempt.goal_id == goal.id)
        .subquery()
    )
    stmt = select(latest.c.question_id).where(latest.c.rn == 1, latest.c.correct.is_(False))
    if not ignore_wait:
        stmt = stmt.where(latest.c.answered_at <= now - RETRY_AFTER)
    return list(session.execute(stmt.order_by(latest.c.answered_at)).scalars())


def _allocate(weights: dict[str, float], n: int) -> dict[str, int]:
    """Divide `n` vagas proporcionalmente (maiores restos)."""
    total = sum(weights.values())
    if n <= 0 or total <= 0:
        return {}
    exact = {k: n * v / total for k, v in weights.items()}
    out = {k: int(v) for k, v in exact.items()}
    left = n - sum(out.values())
    for k in sorted(exact, key=lambda k: exact[k] - out[k], reverse=True)[:left]:
        out[k] += 1
    return {k: v for k, v in out.items() if v}


def _candidates(
    session: Session, goal: StudyGoal, *, exclude: set[str], **where
) -> list[ExamQuestion]:
    other_lang = "espanhol" if goal.language == "ingles" else "ingles"
    stmt = select(ExamQuestion).where(
        ExamQuestion.exam.in_(exams_for(goal)),
        ExamQuestion.active.is_(True),
        (ExamQuestion.language.is_(None)) | (ExamQuestion.language != other_lang),
    )
    for key, value in where.items():
        stmt = stmt.where(getattr(ExamQuestion, key) == value)
    return [q for q in session.execute(stmt).scalars() if q.id not in exclude]


def exams_for(goal: StudyGoal) -> list[str]:
    """De onde saem as questões: a prova do objetivo e, se ela não for o
    Enem, o Enem para completar."""
    return [goal.exam] if goal.exam == "enem" else [goal.exam, "enem"]


def _own(goal: StudyGoal, q: ExamQuestion) -> float:
    """Questão da prova do próprio objetivo pesa mais que a do Enem."""
    return 4.0 if goal.exam != "enem" and q.exam == goal.exam else 1.0


def _pick(rng: random.Random, pool: list[ExamQuestion], k: int, weight) -> list[ExamQuestion]:
    chosen: list[ExamQuestion] = []
    pool = list(pool)
    while pool and len(chosen) < k:
        ws = [max(1e-6, weight(q)) for q in pool]
        q = rng.choices(pool, weights=ws, k=1)[0]
        chosen.append(q)
        pool.remove(q)
    return chosen


def _plan_questions(
    session: Session, goal: StudyGoal, n: int, exclude: set[str], rng: random.Random
) -> tuple[list[ExamQuestion], dict[str, str]]:
    profile = exam_profile(session, goal.exam)
    perf = performance(session, goal)
    weights = {w["subject"]: w["share"] for w in subject_weights(session, goal, perf)}
    alloc = _allocate(weights, n)
    max_year = max(profile.years) if profile.years else 2023

    def weight(q: ExamQuestion) -> float:
        freq = profile.topic_presence.get(q.topic or "", 5) / profile.window
        t = perf["topic"].get(q.topic or "") or Tally()
        weak = 1.0 + (1 - t.smoothed()) if t.n else 1.2
        recency = 1.0 + max(0, 8 - (max_year - q.year)) / 8
        return (0.4 + freq) * weak * recency * _own(goal, q)

    picked: list[ExamQuestion] = []
    reasons: dict[str, str] = {}
    missing = 0
    by_area_missing: Counter = Counter()
    for subject, k in alloc.items():
        pool = _candidates(session, goal, exclude=exclude, subject=subject)
        got = _pick(rng, pool, k, weight)
        for q in got:
            picked.append(q)
            exclude.add(q.id)
            reasons[q.id] = "plan"
        if len(got) < k:
            by_area_missing[taxonomy.subject_area(subject)] += k - len(got)
            missing += k - len(got)
    # Matéria sem questões classificadas (antes da classificação): completa
    # pela área, que toda questão importada já tem.
    for area, k in by_area_missing.items():
        pool = _candidates(session, goal, exclude=exclude, area=area)
        for q in _pick(rng, pool, k, weight):
            picked.append(q)
            exclude.add(q.id)
            reasons[q.id] = "plan"
    return picked, reasons


def _monday(now: datetime) -> datetime:
    d = today(now)
    start = d - timedelta(days=d.weekday())
    return datetime(start.year, start.month, start.day, tzinfo=TZ)


def topic_availability(session: Session, goal: StudyGoal) -> dict[str, dict[str, int]]:
    """Por assunto: quantas questões existem (na língua da pessoa) e quantas ela
    ainda não respondeu."""
    answered = _answered_ids(session, goal)
    other_lang = "espanhol" if goal.language == "ingles" else "ingles"
    rows = session.execute(
        select(ExamQuestion.id, ExamQuestion.topic).where(
            ExamQuestion.exam.in_(exams_for(goal)),
            ExamQuestion.active.is_(True),
            ExamQuestion.topic.is_not(None),
            (ExamQuestion.language.is_(None)) | (ExamQuestion.language != other_lang),
        )
    ).all()
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        slot = out.setdefault(r.topic, {"total": 0, "available": 0})
        slot["total"] += 1
        slot["available"] += r.id not in answered
    return out


def _recent_topics(session: Session, goal: StudyGoal, now: datetime, days: int = 2) -> set[str]:
    rows = session.execute(
        select(ExamQuestion.topic)
        .join(QuestionAttempt, QuestionAttempt.question_id == ExamQuestion.id)
        .where(
            QuestionAttempt.goal_id == goal.id,
            QuestionAttempt.answered_at >= now - timedelta(days=days),
            ExamQuestion.topic.is_not(None),
        )
    ).scalars()
    return set(rows)


def _week_subjects(session: Session, goal: StudyGoal, now: datetime) -> Counter:
    rows = session.execute(
        select(ExamQuestion.subject)
        .join(QuestionAttempt, QuestionAttempt.question_id == ExamQuestion.id)
        .where(
            QuestionAttempt.goal_id == goal.id,
            QuestionAttempt.answered_at >= _monday(now),
            ExamQuestion.subject.is_not(None),
        )
    ).scalars()
    return Counter(rows)


def suggest(
    session: Session,
    goal: StudyGoal,
    *,
    now: datetime | None = None,
    avoid: set[str] | None = None,
    perf: dict | None = None,
) -> dict | None:
    """O assunto do dia: um só, para a sessão ter foco.

    Pesa quanto o assunto cai, quanto a matéria vale no plano, o quanto ela
    ficou para trás nesta semana e quanto a pessoa erra. Fica de fora o que
    ela estudou nos últimos dois dias e o que já domina. Sem questões
    classificadas por assunto não há sugestão, e a sessão é misturada.
    """
    now = now or datetime.now(UTC)
    profile = exam_profile(session, goal.exam)
    perf = perf if perf is not None else performance(session, goal)
    shares = {w["subject"]: w["share"] for w in subject_weights(session, goal, perf)}
    week = _week_subjects(session, goal, now)
    week_total = sum(week.values())
    avail = topic_availability(session, goal)
    skip = _recent_topics(session, goal, now) | (avoid or set())

    best = None
    for topic, presence in profile.topic_presence.items():
        subject = taxonomy.topic_subject(topic)
        if subject not in shares or topic in skip:
            continue
        a = avail.get(topic, {"available": 0})
        if a["available"] < 3:
            continue
        t = perf["topic"].get(topic) or Tally()
        if t.n >= MASTERY_MIN and t.acc >= MASTERY_ACC:
            continue
        target = shares[subject] / 100
        done = week[subject] / week_total if week_total else 0
        behind = max(0.0, target - done)
        score = shares[subject] * (0.3 + presence / 10) * (1.6 - t.smoothed()) * (1 + 3 * behind)
        if best is None or score > best[0]:
            best = (score, topic, presence, t, a, behind)
    if best is None:
        return None
    _, topic, presence, t, a, behind = best
    subject = taxonomy.topic_subject(topic)
    known = f"você acerta {round(t.acc * 100)}%" if t.n else "você ainda não treinou"
    why = f"Cai em {presence} das últimas {profile.window} provas · {known}."
    if behind > 0.08 and week_total >= 10:
        why += f" {taxonomy.subject_name(subject)} ficou para trás nesta semana."
    return {
        "topic": topic,
        "name": taxonomy.topic_name(topic),
        "subject": subject,
        "subject_name": taxonomy.subject_name(subject),
        "area": taxonomy.subject_area(subject),
        "presence": presence,
        "accuracy": round(t.acc, 2) if t.n else None,
        "answered": t.n,
        "available": a["available"],
        "count": min(per_day(goal), a["available"]),
        "why": why,
        "editions": profile.window,
    }


def _topic_questions(
    session: Session,
    goal: StudyGoal,
    topics: list[str],
    count: int,
    *,
    include_wrong: bool,
    order: str,
    rng: random.Random,
    now: datetime,
) -> tuple[list[str], dict[str, str]]:
    """Questões de um ou mais assuntos: as que nunca fez e, se a pessoa quiser,
    até um terço das que errou antes."""
    answered = _answered_ids(session, goal)
    fresh: list[ExamQuestion] = []
    for topic in topics:
        fresh += _candidates(session, goal, exclude=answered, topic=topic)
    wrong: list[ExamQuestion] = []
    if include_wrong:
        pending_wrong = set(retry_pool(session, goal, now, ignore_wait=True))
        for topic in topics:
            wrong += [
                q
                for q in _candidates(session, goal, exclude=set(), topic=topic)
                if q.id in pending_wrong
            ]
    max_year = max((q.year for q in fresh), default=2023)

    def recency(q: ExamQuestion) -> float:
        return (1.0 + max(0, 8 - (max_year - q.year)) / 8) * _own(goal, q)

    room = count // 3 if fresh else count
    take_wrong = _pick(rng, wrong, min(len(wrong), room), lambda q: 1.0)
    take_fresh = _pick(rng, fresh, count - len(take_wrong), recency)
    # Faltando questões novas, completa com mais das erradas.
    if len(take_wrong) + len(take_fresh) < count:
        rest = [q for q in wrong if q not in take_wrong]
        take_wrong += rest[: count - len(take_wrong) - len(take_fresh)]
    chosen = take_fresh + take_wrong
    if order == "recent":
        chosen.sort(key=lambda q: (-q.year, q.number))
    else:
        rng.shuffle(chosen)
    wrong_ids = {q.id for q in take_wrong}
    reasons = {q.id: ("retry" if q.id in wrong_ids else "topic") for q in chosen}
    return [q.id for q in chosen], reasons


def topic_accuracy(
    session: Session, goal: StudyGoal, topics: list[str], *, before: datetime | None = None
) -> dict[str, Tally]:
    """Acerto por assunto pela última resposta de cada questão (antes de
    `before`, se dado)."""
    where = [QuestionAttempt.goal_id == goal.id]
    if before is not None:
        where.append(QuestionAttempt.answered_at < before)
    latest = (
        select(
            QuestionAttempt.question_id,
            QuestionAttempt.correct,
            func.row_number()
            .over(
                partition_by=QuestionAttempt.question_id,
                order_by=QuestionAttempt.answered_at.desc(),
            )
            .label("rn"),
        )
        .where(*where)
        .subquery()
    )
    rows = session.execute(
        select(ExamQuestion.topic, latest.c.correct)
        .join(latest, latest.c.question_id == ExamQuestion.id)
        .where(latest.c.rn == 1, ExamQuestion.topic.in_(topics))
    ).all()
    out: dict[str, Tally] = defaultdict(Tally)
    for r in rows:
        out[r.topic].n += 1
        out[r.topic].correct += bool(r.correct)
    return out


def open_today(session: Session, goal: StudyGoal, now: datetime) -> StudySession | None:
    """A sessão do dia (a sugerida, ou a misturada quando ainda não há
    assuntos para sugerir)."""
    return session.execute(
        select(StudySession)
        .where(
            StudySession.goal_id == goal.id,
            StudySession.kind.in_(("daily", "mixed")),
            StudySession.day == today(now),
        )
        .order_by(StudySession.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def start_session(
    session: Session,
    goal: StudyGoal,
    kind: str,
    *,
    topic: str | None = None,
    topics: list[str] | None = None,
    count: int | None = None,
    include_wrong: bool = True,
    order: str = "mixed",
    now: datetime | None = None,
    seed: int | None = None,
) -> StudySession:
    """Tipos: "daily" (o assunto sugerido do dia), "custom" (assuntos que a
    pessoa escolheu), "topic" (um assunto, pelo raio-x), "mixed" (todas as
    áreas, como na prova), "diagnostic" e "retry"."""
    now = now or datetime.now(UTC)
    rng = random.Random(seed)
    if kind == "daily":
        existing = open_today(session, goal, now)
        if existing is not None and existing.finished_at is None:
            return existing

    answered = _answered_ids(session, goal)
    exclude = set(answered)
    ids: list[str] = []
    reasons: dict[str, str] = {}

    if kind == "daily":
        sug = suggest(session, goal, now=now)
        if sug is None:
            # Sem assuntos classificados ainda: a sessão do dia é misturada.
            kind = "mixed"
        else:
            topic = sug["topic"]
            ids, reasons = _topic_questions(
                session,
                goal,
                [topic],
                per_day(goal),
                include_wrong=True,
                order="mixed",
                rng=rng,
                now=now,
            )
    if kind in ("custom", "topic"):
        chosen = [t for t in (topics or ([topic] if topic else [])) if t in taxonomy.TOPICS]
        if not chosen:
            raise ValueError("unknown topic")
        topic = chosen[0]
        default = TOPIC_SESSION if kind == "topic" else per_day(goal)
        n = max(1, min(30, count or default))
        ids, reasons = _topic_questions(
            session, goal, chosen, n, include_wrong=include_wrong, order=order, rng=rng, now=now
        )
    elif kind == "daily":
        pass
    elif kind == "mixed":
        n = per_day(goal)
        retry = retry_pool(session, goal, now)[: max(1, n // 6)]
        for qid in retry:
            ids.append(qid)
            reasons[qid] = "retry"
        picked, r = _plan_questions(session, goal, n - len(ids), exclude, rng)
        ids += [q.id for q in picked]
        reasons.update(r)
    elif kind == "diagnostic":
        # As questões da própria prova primeiro (as edições mais recentes), e o
        # Enem só para completar uma área.
        plan = taxonomy.DIAGNOSTIC.get(goal.exam, taxonomy.DIAGNOSTIC["enem"])
        recent_own = set(exam_profile(session, goal.exam).years[-5:])
        recent_enem = set(exam_profile(session, "enem").years[-5:])
        for area, k in plan.items():
            pool = _candidates(session, goal, exclude=exclude, area=area)
            own = [q for q in pool if q.exam == goal.exam and q.year in recent_own]
            got = _pick(rng, own, k, lambda q: 1.0)
            if len(got) < k:
                rest = [
                    q for q in pool if q.exam == "enem" and q.year in recent_enem and q not in got
                ]
                got += _pick(rng, rest, k - len(got), lambda q: 1.0)
            for q in got:
                ids.append(q.id)
                reasons[q.id] = "diagnostic"
    elif kind == "retry":
        for qid in retry_pool(session, goal, now, ignore_wait=True)[:RETRY_SESSION]:
            ids.append(qid)
            reasons[qid] = "retry"
    else:
        raise ValueError("unknown kind")

    est = estimate(session, goal)
    study = StudySession(
        id=uuid7(),
        user_id=goal.user_id,
        goal_id=goal.id,
        kind=kind,
        topic=topic,
        question_ids=ids,
        reasons=reasons,
        day=today(now),
        created_at=now,
        estimate_before=est["weighted"],
    )
    session.add(study)
    session.flush()
    return study


def get_session(session: Session, user_id: str, session_id: str) -> StudySession:
    study = session.get(StudySession, session_id)
    if study is None or study.user_id != user_id:
        raise SessionNotFound
    return study


def session_attempts(session: Session, study: StudySession) -> dict[str, QuestionAttempt]:
    rows = session.execute(
        select(QuestionAttempt)
        .where(QuestionAttempt.session_id == study.id)
        .order_by(QuestionAttempt.answered_at)
    ).scalars()
    return {a.question_id: a for a in rows}


def diagnostic_text(exam: str) -> str:
    if exam == "psum":
        return (
            "12 questões das provas da Unit, com mais de Natureza, como no PSUM: "
            "o plano fica sabendo de onde você parte."
        )
    return "Três questões de cada área, para o plano saber de onde você parte."


def session_reason(session: Session, study: StudySession) -> str:
    """A frase de "por que esta sessão", a partir do que ela tem."""
    goal = session.get(StudyGoal, study.goal_id)
    profile = exam_profile(session, goal.exam if goal else "enem")
    questions = [session.get(ExamQuestion, qid) for qid in study.question_ids]
    topics = Counter(q.topic for q in questions if q and q.topic)
    retry = sum(1 for r in study.reasons.values() if r == "retry")
    if study.kind == "diagnostic":
        return diagnostic_text(goal.exam if goal else "enem")
    ranked = sorted(topics, key=lambda t: (-profile.topic_presence.get(t, 0), -topics[t]))[:2]
    parts = []
    if ranked:
        names = [taxonomy.topic_name(t) or t for t in ranked]
        always = all(profile.topic_presence.get(t, 0) >= profile.window - 1 for t in ranked)
        how = "caem em quase toda prova" if always else "caem com frequência"
        parts.append(f"{' e '.join(names)} {how}.")
    else:
        top = Counter(q.area for q in questions if q)
        if top:
            area = taxonomy.AREAS[top.most_common(1)[0][0]].lower()
            parts.append(f"Mais {area}, que pesa mais no seu curso.")
    if retry:
        parts.append(
            f"{retry} {'é uma questão' if retry == 1 else 'são questões'} que você errou antes."
        )
    return " ".join(parts)


# ---------------------------------------------------------------- correção e cards


def _clip(text: str, limit: int) -> str:
    graphemes = regex.findall(r"\X", text.strip())
    if len(graphemes) <= limit:
        return text.strip()
    return "".join(graphemes[: limit - 1]).rstrip() + "…"


def _plain(markdown: str | None) -> str:
    text = regex.sub(r"!\[[^\]]*\]\([^)]*\)", "", markdown or "")
    text = regex.sub(r"[*_`#>]+", "", text)
    return regex.sub(r"\s+", " ", text).strip()


def card_for(q: ExamQuestion) -> tuple[str, str]:
    if q.card_front and q.card_back:
        return _clip(q.card_front, FRONT_MAX_GRAPHEMES), _clip(q.card_back, BACK_MAX_GRAPHEMES)
    stem = _plain(q.stem) or _plain(q.context) or "questão"
    label = taxonomy.source_label(q.exam, q.year, q.number, q.id).replace(" · ", ", ")
    front = _clip(f"{label}: {stem}", FRONT_MAX_GRAPHEMES)
    alt = next((a for a in q.alternatives if a["letter"] == q.answer), {})
    answer = alt.get("text") or "(alternativa em imagem)"
    back_text = f"{q.answer}) {answer}"
    if q.explanation:
        back_text += f" — {_plain(q.explanation)}"
    return front, _clip(back_text, BACK_MAX_GRAPHEMES)


def ensure_errors_deck(session: Session, goal: StudyGoal, device_id: str, now: datetime) -> str:
    from app.sync import service as sync  # import local: evita ciclo

    if goal.errors_deck_id:
        deck = session.get(Deck, goal.errors_deck_id)
        if deck is not None and deck.deleted_at is None and deck.user_id == goal.user_id:
            return deck.id
    deck_id = uuid7()
    sync.push(
        session,
        goal.user_id,
        "decks",
        [
            {
                "id": deck_id,
                "name": errors_deck_name(goal.exam),
                "description": "As questões do Enem que você errou, para não errar de novo.",
                "updated_at": now,
                "device_id": device_id,
            }
        ],
    )
    goal.errors_deck_id = deck_id
    session.flush()
    return deck_id


def _push_card(session: Session, user_id: str, row: dict) -> None:
    from app.sync import service as sync

    sync.push(session, user_id, "cards", [row])


@dataclass
class AnswerResult:
    attempt: QuestionAttempt
    question: ExamQuestion
    card_id: str | None


def answer(
    session: Session,
    user_id: str,
    device_id: str,
    session_id: str,
    question_id: str,
    choice: str | None,
    elapsed_ms: int | None,
    *,
    now: datetime | None = None,
) -> AnswerResult:
    now = now or datetime.now(UTC)
    study = get_session(session, user_id, session_id)
    if question_id not in study.question_ids:
        raise QuestionNotInSession
    q = session.get(ExamQuestion, question_id)
    existing = session_attempts(session, study).get(question_id)
    if existing is not None:
        # Repetido (duplo toque, rede que reenviou): devolve o que já valeu.
        return AnswerResult(existing, q, existing.card_id)

    goal = session.get(StudyGoal, study.goal_id)
    choice = (choice or "").strip().upper() or None
    correct = choice is not None and choice == q.answer
    attempt = QuestionAttempt(
        id=uuid7(),
        user_id=user_id,
        goal_id=goal.id,
        session_id=study.id,
        question_id=q.id,
        choice=choice,
        correct=correct,
        elapsed_ms=max(0, min(int(elapsed_ms), 3_600_000)) if elapsed_ms is not None else None,
        answered_at=now,
    )
    if not correct and goal.errors_to_cards:
        deck_id = ensure_errors_deck(session, goal, device_id, now)
        front, back = card_for(q)
        card_id = uuid7()
        tags = ["enem"] + ([q.subject] if q.subject else [])
        _push_card(
            session,
            user_id,
            {
                "id": card_id,
                "deck_id": deck_id,
                "front": front,
                "back": back,
                "tags": tags,
                "updated_at": now,
                "device_id": device_id,
            },
        )
        attempt.card_id = card_id
    session.add(attempt)
    session.flush()
    return AnswerResult(attempt, q, attempt.card_id)


def remove_error_card(
    session: Session, user_id: str, device_id: str, attempt_id: str, *, now: datetime | None = None
) -> bool:
    """O "Desfazer" do card criado por um erro: apaga o card (tombstone na
    sincronia), e a resposta continua contando."""
    now = now or datetime.now(UTC)
    attempt = session.get(QuestionAttempt, attempt_id)
    if attempt is None or attempt.user_id != user_id or not attempt.card_id:
        return False
    card = session.get(Card, attempt.card_id)
    if card is not None and card.deleted_at is None:
        _push_card(
            session,
            user_id,
            {
                "id": card.id,
                "deck_id": card.deck_id,
                "front": card.front,
                "back": card.back,
                "tags": card.tags,
                "updated_at": now,
                "deleted_at": now,
                "device_id": device_id,
            },
        )
    attempt.card_id = None
    session.flush()
    return True


def restore_error_card(
    session: Session, user_id: str, device_id: str, attempt_id: str, *, now: datetime | None = None
) -> str | None:
    """Volta o card de um erro que a pessoa tinha removido."""
    now = now or datetime.now(UTC)
    attempt = session.get(QuestionAttempt, attempt_id)
    if attempt is None or attempt.user_id != user_id or attempt.correct or attempt.card_id:
        return attempt.card_id if attempt else None
    goal = session.get(StudyGoal, attempt.goal_id)
    q = session.get(ExamQuestion, attempt.question_id)
    deck_id = ensure_errors_deck(session, goal, device_id, now)
    front, back = card_for(q)
    card_id = uuid7()
    tags = ["enem"] + ([q.subject] if q.subject else [])
    _push_card(
        session,
        user_id,
        {
            "id": card_id,
            "deck_id": deck_id,
            "front": front,
            "back": back,
            "tags": tags,
            "updated_at": now,
            "device_id": device_id,
        },
    )
    attempt.card_id = card_id
    session.flush()
    return card_id


# ---------------------------------------------------------------- estimativa


def area_score(t: Tally) -> float:
    """Nota de 0 a 1000 a partir do acerto, aproximando a escala do Enem.

    Não é a TRI: sem os parâmetros das questões, o acerto suavizado vira nota
    por uma curva que bate com a faixa típica (chute ≈ 400, metade ≈ 590,
    80% ≈ 780). Quando houver `irt_*`, esta função é trocada pela estimativa
    da TRI e `method` passa a "irt".
    """
    p = t.smoothed(prior=0.3, k=4)
    return round(300 + 620 * (p**1.1), 0)


def _points_estimate(session: Session, goal: StudyGoal, perf: dict) -> dict:
    """Prova de pontos por acerto (PSUM): quantas questões de cada área a
    pessoa acertaria e a pontuação com os pesos da 1ª fase."""
    structure = taxonomy.STRUCTURE[goal.exam]
    w = (course_of(session, goal).weights if goal.course_id else None) or {}
    hits = {}
    for area, count in structure.items():
        t = perf["area"].get(area)
        if t and t.n >= MIN_FOR_ESTIMATE:
            hits[area] = round(count * t.smoothed(prior=0.3, k=4), 1)
    points = None
    if len(hits) == len(structure):
        points = round(sum(_weight(w, a) * h for a, h in hits.items()), 0)
    return {
        "areas": hits,
        "weighted": points,
        "answered": sum(t.n for t in perf["area"].values()),
        "method": "points",
        "max": sum(_weight(w, a) * c for a, c in structure.items()),
        "hits": round(sum(hits.values()), 0) if len(hits) == len(structure) else None,
        "hits_max": sum(structure.values()),
        "area_max": dict(structure),
    }


def estimate(session: Session, goal: StudyGoal, perf: dict | None = None) -> dict:
    perf = perf if perf is not None else performance(session, goal)
    if goal.exam in taxonomy.STRUCTURE:
        return _points_estimate(session, goal, perf)
    areas = {
        a: area_score(t) for a, t in perf["area"].items() if t.n >= MIN_FOR_ESTIMATE and a in AREAS
    }
    w = (course_of(session, goal).weights if goal.course_id else None) or {}
    weighted = None
    if len(areas) == len(AREAS):
        num = sum(_weight(w, a) * s for a, s in areas.items())
        den = sum(_weight(w, a) for a in areas)
        if goal.essay_estimate is not None:
            wr = _weight(w, "redacao")
            num += wr * goal.essay_estimate
            den += wr
        weighted = round(num / den, 0) if den else None
    answered = sum(t.n for t in perf["area"].values())
    return {
        "areas": areas,
        "weighted": weighted,
        "answered": answered,
        "method": "accuracy",
        "max": None,
        "hits": None,
        "hits_max": None,
        "area_max": {},
    }


def snapshot_estimate(session: Session, goal: StudyGoal, now: datetime | None = None) -> dict:
    est = estimate(session, goal)
    stmt = pg_insert(GoalEstimate).values(
        goal_id=goal.id,
        day=today(now),
        user_id=goal.user_id,
        areas=est["areas"],
        weighted=est["weighted"],
        answered=est["answered"],
        method=est["method"],
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["goal_id", "day"],
        set_={k: stmt.excluded[k] for k in ("areas", "weighted", "answered", "method")},
    )
    session.execute(stmt)
    session.flush()
    return est


def finish_session(session: Session, study: StudySession, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    goal = session.get(StudyGoal, study.goal_id)
    if study.finished_at is None:
        study.finished_at = now
    est = snapshot_estimate(session, goal, now)
    session.flush()
    return est


def estimate_series(session: Session, goal: StudyGoal, weeks: int = 8) -> list[tuple[date, float]]:
    since = date.today() - timedelta(weeks=weeks)
    rows = session.execute(
        select(GoalEstimate.day, GoalEstimate.weighted)
        .where(
            GoalEstimate.goal_id == goal.id,
            GoalEstimate.day >= since,
            GoalEstimate.weighted.is_not(None),
        )
        .order_by(GoalEstimate.day)
    ).all()
    return [(r.day, r.weighted) for r in rows]


def cutoff_for(course: SisuCourse | None, modality: str) -> float | None:
    if course is None:
        return None
    return (course.cutoffs or {}).get(modality) or (course.cutoffs or {}).get("ampla")
