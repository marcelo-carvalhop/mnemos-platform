"""Provas (Enem) pela API.

    GET  /v1/exams/courses?q=        busca no catálogo do Sisu
    GET  /v1/exams/goal              o objetivo ativo (404 goal_missing)
    PUT  /v1/exams/goal              cria ou muda o objetivo
    POST /v1/exams/goal/restart      recomeça o plano do zero
    GET  /v1/exams/plan              o plano: ritmo, pesos, por onde começar
    PUT  /v1/exams/weights           ajusta os pesos das matérias
    GET  /v1/exams/home              a aba Provas
    POST /v1/exams/sessions          começa (ou retoma) uma sessão
    GET  /v1/exams/sessions/{id}     as questões da sessão
    POST /v1/exams/sessions/{id}/answers   responde uma questão
    POST /v1/exams/sessions/{id}/finish    fecha a sessão e devolve o resumo
    DELETE /v1/exams/attempts/{id}/card    tira o card criado por um erro
    POST /v1/exams/attempts/{id}/card      devolve o card
    GET  /v1/exams/profile           o raio-x da prova
    GET  /v1/exams/readiness         quão perto da meta

A resposta certa de uma questão só sai depois de respondida.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.deps import CurrentUser, DbSession, Identity
from app.models import Card, ExamQuestion, QuestionAttempt, SisuCourse, StudyGoal, StudySession
from app.provas import service, taxonomy

router = APIRouter(prefix="/v1/exams", tags=["exams"])

_DAY_LABELS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def _goal_or_404(session, user_id) -> StudyGoal:
    try:
        return service.require_goal(session, user_id)
    except service.GoalMissing as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="goal_missing") from exc


# ---------------------------------------------------------------- cursos


class CourseOut(BaseModel):
    id: str
    name: str
    institution: str
    institution_short: str
    campus: str
    city: str
    state: str
    degree: str
    shift: str
    weights: dict[str, float]
    cutoffs: dict[str, float]
    sisu_year: int
    # "sisu" | "vestibular"
    admission: str = "sisu"
    admission_note: str | None = None


def _course(c: SisuCourse | None) -> CourseOut | None:
    if c is None:
        return None
    return CourseOut(
        id=c.id,
        name=c.name,
        institution=c.institution,
        institution_short=c.institution_short,
        campus=c.campus,
        city=c.city,
        state=c.state,
        degree=c.degree,
        shift=c.shift,
        weights={k: float(v) for k, v in (c.weights or {}).items()},
        cutoffs={k: float(v) for k, v in (c.cutoffs or {}).items()},
        sisu_year=c.sisu_year,
        admission=c.admission or "sisu",
        admission_note=c.admission_note,
    )


class CoursesResponse(BaseModel):
    courses: list[CourseOut]


@router.get("/courses", operation_id="searchExamCourses", response_model=CoursesResponse)
def search_courses(
    _user: CurrentUser, session: DbSession, q: str = Query(min_length=2, max_length=120)
) -> CoursesResponse:
    return CoursesResponse(courses=[_course(c) for c in service.search_courses(session, q)])


# ---------------------------------------------------------------- objetivo


class GoalIn(BaseModel):
    course_id: str | None = None
    second_course_id: str | None = None
    modality: Literal["ampla", "cotas"] = "ampla"
    exam_date: date | None = None
    hours_per_week: int = Field(default=6, ge=1, le=60)
    days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4], max_length=7)
    language: Literal["ingles", "espanhol"] = "ingles"
    prior_score: float | None = Field(default=None, ge=0, le=1000)
    start_mode: Literal["diagnostic", "self", "basic"] = "diagnostic"
    self_levels: dict[str, Literal["fraco", "ok", "forte"]] = Field(default_factory=dict)
    essay_estimate: float | None = Field(default=None, ge=0, le=1000)
    errors_to_cards: bool = True
    reminder: bool = True


class GoalPatch(BaseModel):
    """Os ajustes mudam um campo por vez; o que não vier fica como está."""

    course_id: str | None = None
    second_course_id: str | None = None
    modality: Literal["ampla", "cotas"] | None = None
    exam_date: date | None = None
    hours_per_week: int | None = Field(default=None, ge=1, le=60)
    days: list[int] | None = Field(default=None, max_length=7)
    language: Literal["ingles", "espanhol"] | None = None
    prior_score: float | None = Field(default=None, ge=0, le=1000)
    start_mode: Literal["diagnostic", "self", "basic"] | None = None
    self_levels: dict[str, Literal["fraco", "ok", "forte"]] | None = None
    essay_estimate: float | None = Field(default=None, ge=0, le=1000)
    errors_to_cards: bool | None = None
    reminder: bool | None = None


class GoalOut(BaseModel):
    id: str
    exam: str
    exam_name: str = "Enem"
    course: CourseOut | None
    second_course: CourseOut | None
    modality: str
    exam_date: date | None
    exam_date_estimated: bool
    hours_per_week: int
    days: list[int]
    language: str
    prior_score: float | None
    start_mode: str
    self_levels: dict[str, str]
    essay_estimate: float | None
    errors_to_cards: bool
    reminder: bool
    adjusted_weights: int
    created_at: datetime
    diagnostic_done: bool
    last_diagnostic_at: datetime | None


def _goal_out(session, goal: StudyGoal) -> GoalOut:
    last_diag = session.execute(
        select(func.max(StudySession.finished_at)).where(
            StudySession.goal_id == goal.id, StudySession.kind == "diagnostic"
        )
    ).scalar_one_or_none()
    return GoalOut(
        id=goal.id,
        exam=goal.exam,
        exam_name=taxonomy.EXAMS.get(goal.exam, goal.exam),
        course=_course(service.course_of(session, goal)),
        second_course=_course(
            session.get(SisuCourse, goal.second_course_id) if goal.second_course_id else None
        ),
        modality=goal.modality,
        exam_date=goal.exam_date,
        exam_date_estimated=goal.exam_date == service.default_exam_date(goal.created_at, goal.exam),
        hours_per_week=goal.hours_per_week,
        days=list(goal.days or []),
        language=goal.language,
        prior_score=goal.prior_score,
        start_mode=goal.start_mode,
        self_levels=dict(goal.self_levels or {}),
        essay_estimate=goal.essay_estimate,
        errors_to_cards=goal.errors_to_cards,
        reminder=goal.reminder,
        adjusted_weights=len(goal.weight_overrides or {}),
        created_at=goal.created_at,
        diagnostic_done=last_diag is not None,
        last_diagnostic_at=last_diag,
    )


def _clean_days(days: list[int]) -> list[int]:
    return sorted({d for d in days if 0 <= d <= 6})


@router.get("/goal", operation_id="getExamGoal", response_model=GoalOut)
def get_goal(user_id: CurrentUser, session: DbSession) -> GoalOut:
    return _goal_out(session, _goal_or_404(session, user_id))


@router.put("/goal", operation_id="saveExamGoal", response_model=GoalOut)
def save_goal(body: GoalIn, user_id: CurrentUser, session: DbSession) -> GoalOut:
    values = body.model_dump()
    values["days"] = _clean_days(values["days"]) or [0, 1, 2, 3, 4]
    try:
        goal = service.save_goal(session, user_id, values)
    except service.UnknownCourse as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="unknown_course") from exc
    session.commit()
    return _goal_out(session, goal)


@router.patch("/goal", operation_id="updateExamGoal", response_model=GoalOut)
def patch_goal(body: GoalPatch, user_id: CurrentUser, session: DbSession) -> GoalOut:
    _goal_or_404(session, user_id)
    values = body.model_dump(exclude_unset=True)
    if "days" in values and values["days"] is not None:
        values["days"] = _clean_days(values["days"]) or [0, 1, 2, 3, 4]
    try:
        goal = service.save_goal(session, user_id, values)
    except service.UnknownCourse as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="unknown_course") from exc
    session.commit()
    return _goal_out(session, goal)


class RestartResponse(BaseModel):
    restarted: bool


@router.post("/goal/restart", operation_id="restartExamGoal", response_model=RestartResponse)
def restart(user_id: CurrentUser, session: DbSession) -> RestartResponse:
    goal = _goal_or_404(session, user_id)
    service.restart_goal(session, goal)
    session.commit()
    return RestartResponse(restarted=True)


# ---------------------------------------------------------------- plano e pesos


class SubjectWeight(BaseModel):
    subject: str
    name: str
    area: str
    suggested: float
    share: float
    override: float


class FocusTopic(BaseModel):
    topic: str
    name: str
    subject: str
    presence: int
    why: str


class PlanResponse(BaseModel):
    days_left: int
    exam_date: date
    exam_date_estimated: bool
    weekly_questions: int
    per_day: int
    minutes_per_day: int
    study_days: list[int]
    simulados_per_month: int
    subjects: list[SubjectWeight]
    focus: list[FocusTopic]
    cutoff: float | None


def _focus(session, goal: StudyGoal, perf, k: int = 4) -> list[FocusTopic]:
    profile = service.exam_profile(session, goal.exam)
    area_w = service._area_weights(service.course_of(session, goal))
    other = "espanhol" if goal.language == "ingles" else "ingles"
    scored = []
    for topic, presence in profile.topic_presence.items():
        subject = taxonomy.topic_subject(topic)
        if subject == other:
            continue
        t = perf["topic"].get(topic) or service.Tally()
        if t.n >= service.MASTERY_MIN and t.acc >= service.MASTERY_ACC:
            continue
        weight = presence * area_w[taxonomy.subject_area(subject)] * (1 + (1 - t.smoothed()))
        scored.append((weight, topic, presence, t))
    out = []
    for _, topic, presence, t in sorted(scored, reverse=True)[:k]:
        if presence >= profile.window - 1:
            why = "Cai em quase toda prova"
        elif t.n:
            why = f"Você acerta {round(t.acc * 100)}%"
        else:
            why = f"Caiu em {presence} das últimas {profile.window} provas"
        out.append(
            FocusTopic(
                topic=topic,
                name=taxonomy.topic_name(topic),
                subject=taxonomy.subject_name(taxonomy.topic_subject(topic)),
                presence=presence,
                why=why,
            )
        )
    return out


def _days_left(goal: StudyGoal, now: datetime) -> int:
    exam = goal.exam_date or service.default_exam_date(now, goal.exam)
    return max(0, (exam - service.today(now)).days)


@router.get("/plan", operation_id="getExamPlan", response_model=PlanResponse)
def get_plan(user_id: CurrentUser, session: DbSession) -> PlanResponse:
    goal = _goal_or_404(session, user_id)
    now = datetime.now(UTC)
    perf = service.performance(session, goal)
    weekly = service.weekly_questions(goal.hours_per_week)
    days = len(goal.days or []) or 1
    return PlanResponse(
        days_left=_days_left(goal, now),
        exam_date=goal.exam_date or service.default_exam_date(now, goal.exam),
        exam_date_estimated=goal.exam_date == service.default_exam_date(goal.created_at, goal.exam),
        weekly_questions=weekly,
        per_day=service.per_day(goal),
        minutes_per_day=round(goal.hours_per_week * 60 / days),
        study_days=list(goal.days or []),
        simulados_per_month=1 if goal.hours_per_week < 15 else 2,
        subjects=[SubjectWeight(**w) for w in service.subject_weights(session, goal, perf)],
        focus=_focus(session, goal, perf),
        cutoff=service.cutoff_for(service.course_of(session, goal), goal.modality),
    )


class WeightsIn(BaseModel):
    # matéria → multiplicador do peso sugerido (1 = sugerido)
    overrides: dict[str, float] = Field(default_factory=dict)


class WeightsResponse(BaseModel):
    subjects: list[SubjectWeight]
    weekly_questions: int


@router.put("/weights", operation_id="setExamWeights", response_model=WeightsResponse)
def set_weights(body: WeightsIn, user_id: CurrentUser, session: DbSession) -> WeightsResponse:
    goal = _goal_or_404(session, user_id)
    service.set_overrides(session, goal, body.overrides)
    session.commit()
    return WeightsResponse(
        subjects=[SubjectWeight(**w) for w in service.subject_weights(session, goal)],
        weekly_questions=service.weekly_questions(goal.hours_per_week),
    )


# ---------------------------------------------------------------- início


class MixItem(BaseModel):
    label: str
    count: int


class TodayOut(BaseModel):
    session_id: str | None
    kind: str
    total: int
    done: int
    finished: bool
    minutes: int
    mix: list[MixItem]
    why: str
    # O assunto da sessão do dia, quando ela é de um assunto só.
    topic: str | None = None
    topic_name: str | None = None
    subject_name: str | None = None


class SuggestionOut(BaseModel):
    topic: str
    name: str
    subject: str
    subject_name: str
    area: str
    presence: int
    accuracy: float | None
    answered: int
    available: int
    count: int
    why: str
    editions: int = 10


class WeekDay(BaseModel):
    label: str
    state: Literal["done", "partial", "todo", "off"]


class EstimateOut(BaseModel):
    weighted: float | None
    areas: dict[str, float]
    answered: int
    cutoff: float | None
    change_30d: float | None
    # "accuracy" (escala do Enem, 0–1000) ou "points" (pontos da 1ª fase,
    # como no PSUM: acertos × peso, até `max`).
    method: str = "accuracy"
    max: float | None = None
    hits: float | None = None
    hits_max: int | None = None


class HomeResponse(BaseModel):
    goal: GoalOut
    days_left: int
    week_index: int
    today: TodayOut
    estimate: EstimateOut
    week: list[WeekDay]
    error_cards: int
    questions_available: int
    suggestion: SuggestionOut | None = None


def _mix(session, ids: list[str], reasons: dict[str, str]) -> list[MixItem]:
    counts: Counter = Counter()
    retry = 0
    for qid in ids:
        if reasons.get(qid) == "retry":
            retry += 1
            continue
        q = session.get(ExamQuestion, qid)
        if q:
            counts[taxonomy.AREAS[q.area]] += 1
    items = [MixItem(label=k, count=v) for k, v in counts.most_common()]
    if retry:
        items.append(MixItem(label="Erros para refazer", count=retry))
    return items


def _estimate_out(session, goal: StudyGoal) -> EstimateOut:
    est = service.estimate(session, goal)
    series = service.estimate_series(session, goal, weeks=5)
    change = None
    if est["weighted"] is not None and series:
        month_ago = date.today() - timedelta(days=30)
        base = next((v for d, v in series if d >= month_ago), None)
        if base is not None:
            change = round(est["weighted"] - base, 0)
    return EstimateOut(
        weighted=est["weighted"],
        areas=est["areas"],
        answered=est["answered"],
        cutoff=service.cutoff_for(service.course_of(session, goal), goal.modality),
        change_30d=change,
        method=est["method"],
        max=est["max"],
        hits=est["hits"],
        hits_max=est["hits_max"],
    )


@router.get("/home", operation_id="getExamHome", response_model=HomeResponse)
def home(user_id: CurrentUser, session: DbSession) -> HomeResponse:
    goal = _goal_or_404(session, user_id)
    now = datetime.now(UTC)
    today_date = service.today(now)
    open_s = service.open_today(session, goal, now)
    sug = None
    diag_done = session.execute(
        select(func.count()).where(
            StudySession.goal_id == goal.id,
            StudySession.kind == "diagnostic",
            StudySession.finished_at.is_not(None),
        )
    ).scalar_one()
    if open_s is not None:
        attempts = service.session_attempts(session, open_s)
        elapsed = sum((a.elapsed_ms or 0) for a in attempts.values())
        remaining = len(open_s.question_ids) - len(attempts)
        today = TodayOut(
            session_id=open_s.id,
            kind=open_s.kind,
            total=len(open_s.question_ids),
            done=len(attempts),
            finished=open_s.finished_at is not None,
            minutes=max(1, round(remaining * 2.5)) if remaining else round(elapsed / 60000),
            mix=_mix(session, open_s.question_ids, open_s.reasons),
            why=service.session_reason(session, open_s),
            topic=open_s.topic if open_s.kind == "daily" else None,
            topic_name=taxonomy.topic_name(open_s.topic) if open_s.kind == "daily" else None,
            subject_name=(
                taxonomy.subject_name(taxonomy.topic_subject(open_s.topic))
                if open_s.kind == "daily" and open_s.topic in taxonomy.TOPICS
                else None
            ),
        )
    else:
        n = (
            sum(taxonomy.DIAGNOSTIC.get(goal.exam, taxonomy.DIAGNOSTIC["enem"]).values())
            if (goal.start_mode == "diagnostic" and not diag_done)
            else service.per_day(goal)
        )
        kind = "diagnostic" if (goal.start_mode == "diagnostic" and not diag_done) else "daily"
        sug = service.suggest(session, goal, now=now) if kind == "daily" else None
        if sug:
            n = sug["count"]
        today = TodayOut(
            session_id=None,
            kind=kind,
            total=n,
            done=0,
            finished=False,
            minutes=max(5, round(n * 1.7)),
            mix=[],
            why=(
                service.diagnostic_text(goal.exam)
                if kind == "diagnostic"
                else sug["why"]
                if sug
                else "Montada pelo seu plano: o que mais cai, onde você mais erra."
            ),
            topic=sug["topic"] if sug else None,
            topic_name=sug["name"] if sug else None,
            subject_name=sug["subject_name"] if sug else None,
        )

    # Semana: segunda a domingo, marcando os dias de estudo.
    monday = today_date - timedelta(days=today_date.weekday())
    sessions = session.execute(
        select(StudySession.day, StudySession.finished_at).where(
            StudySession.goal_id == goal.id, StudySession.day >= monday
        )
    ).all()
    finished_days = {s.day for s in sessions if s.finished_at}
    started_days = {s.day for s in sessions}
    week = []
    for i in range(7):
        d = monday + timedelta(days=i)
        if i not in (goal.days or []) and d not in started_days:
            continue
        state = "done" if d in finished_days else "partial" if d in started_days else "todo"
        week.append(WeekDay(label=_DAY_LABELS[i], state=state))

    error_cards = 0
    if goal.errors_deck_id:
        error_cards = session.execute(
            select(func.count()).where(
                Card.deck_id == goal.errors_deck_id,
                Card.user_id == user_id,
                Card.deleted_at.is_(None),
            )
        ).scalar_one()

    return HomeResponse(
        goal=_goal_out(session, goal),
        days_left=_days_left(goal, now),
        week_index=max(1, (today_date - service.today(goal.created_at)).days // 7 + 1),
        today=today,
        suggestion=SuggestionOut(**sug) if (open_s is None and sug) else None,
        estimate=_estimate_out(session, goal),
        week=week,
        error_cards=error_cards,
        questions_available=session.execute(
            select(func.count()).where(
                ExamQuestion.exam.in_(service.exams_for(goal)),
                ExamQuestion.active.is_(True),
            )
        ).scalar_one(),
    )


# ---------------------------------------------------------------- sessões


class AlternativeOut(BaseModel):
    letter: str
    text: str | None
    image: str | None


class AttemptOut(BaseModel):
    attempt_id: str
    choice: str | None
    correct: bool
    answer: str
    explanation: str | None
    trap: str | None
    card_id: str | None


class QuestionOut(BaseModel):
    id: str
    year: int
    number: int
    kind: str
    origin: str
    area: str
    area_name: str
    subject: str | None
    subject_name: str | None
    topic: str | None
    topic_name: str | None
    topic_presence: int | None
    editions: int = 10
    source_label: str = ""
    context: str | None
    stem: str | None
    alternatives: list[AlternativeOut]
    reason: str
    # Preenchido quando já respondida nesta sessão.
    result: AttemptOut | None = None


class SessionOut(BaseModel):
    id: str
    kind: str
    topic: str | None
    topic_name: str | None
    total: int
    done: int
    correct: int
    finished: bool
    why: str
    questions: list[QuestionOut]
    exam_name: str = "Enem"


def _attempt_out(a: QuestionAttempt, q: ExamQuestion) -> AttemptOut:
    return AttemptOut(
        attempt_id=a.id,
        choice=a.choice,
        correct=a.correct,
        answer=q.answer,
        explanation=q.explanation,
        trap=q.trap,
        card_id=a.card_id,
    )


def _question_out(
    session, q: ExamQuestion, reason: str, attempt: QuestionAttempt | None
) -> QuestionOut:
    profile = service.exam_profile(session, q.exam)
    return QuestionOut(
        id=q.id,
        year=q.year,
        number=q.number,
        kind=q.kind,
        origin=q.origin,
        area=q.area,
        area_name=taxonomy.AREAS[q.area],
        subject=q.subject,
        subject_name=taxonomy.subject_name(q.subject),
        topic=q.topic,
        topic_name=taxonomy.topic_name(q.topic),
        topic_presence=profile.topic_presence.get(q.topic) if q.topic else None,
        editions=profile.window,
        source_label=taxonomy.source_label(q.exam, q.year, q.number, q.id),
        context=q.context,
        stem=q.stem,
        alternatives=[AlternativeOut(**a) for a in q.alternatives],
        reason=reason,
        result=_attempt_out(attempt, q) if attempt else None,
    )


def _session_out(session, study: StudySession) -> SessionOut:
    attempts = service.session_attempts(session, study)
    questions = []
    for qid in study.question_ids:
        q = session.get(ExamQuestion, qid)
        if q is not None:
            questions.append(
                _question_out(session, q, study.reasons.get(qid, "plan"), attempts.get(qid))
            )
    goal = session.get(StudyGoal, study.goal_id)
    return SessionOut(
        exam_name=taxonomy.EXAMS.get(goal.exam if goal else "enem", "Enem"),
        id=study.id,
        kind=study.kind,
        topic=study.topic,
        topic_name=taxonomy.topic_name(study.topic),
        total=len(questions),
        done=len(attempts),
        correct=sum(1 for a in attempts.values() if a.correct),
        finished=study.finished_at is not None,
        why=service.session_reason(session, study),
        questions=questions,
    )


class SessionIn(BaseModel):
    kind: Literal["daily", "custom", "mixed", "diagnostic", "topic", "retry"] = "daily"
    topic: str | None = None
    # "custom": os assuntos escolhidos, quantas questões e de que jeito.
    topics: list[str] | None = Field(default=None, max_length=12)
    count: int | None = Field(default=None, ge=1, le=30)
    include_wrong: bool = True
    order: Literal["recent", "mixed"] = "mixed"


@router.post("/sessions", operation_id="startExamSession", response_model=SessionOut)
def start(body: SessionIn, user_id: CurrentUser, session: DbSession) -> SessionOut:
    goal = _goal_or_404(session, user_id)
    try:
        study = service.start_session(
            session,
            goal,
            body.kind,
            topic=body.topic,
            topics=body.topics,
            count=body.count,
            include_wrong=body.include_wrong,
            order=body.order,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="unknown_topic") from exc
    if not study.question_ids:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="no_questions")
    session.commit()
    return _session_out(session, study)


@router.get("/sessions/{session_id}", operation_id="getExamSession", response_model=SessionOut)
def get_one(session_id: str, user_id: CurrentUser, session: DbSession) -> SessionOut:
    try:
        study = service.get_session(session, user_id, session_id)
    except service.SessionNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="session_not_found") from exc
    return _session_out(session, study)


class AnswerIn(BaseModel):
    question_id: str = Field(max_length=64)
    # Letra marcada; null = deixou em branco.
    choice: str | None = Field(default=None, max_length=2)
    elapsed_ms: int | None = Field(default=None, ge=0)


@router.post(
    "/sessions/{session_id}/answers", operation_id="answerExamQuestion", response_model=AttemptOut
)
def answer(session_id: str, body: AnswerIn, identity: Identity, session: DbSession) -> AttemptOut:
    user_id, device_id = identity
    try:
        result = service.answer(
            session, user_id, device_id, session_id, body.question_id, body.choice, body.elapsed_ms
        )
    except service.SessionNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="session_not_found") from exc
    except service.QuestionNotInSession as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="question_not_in_session"
        ) from exc
    session.commit()
    return _attempt_out(result.attempt, result.question)


class ErrorItem(BaseModel):
    attempt_id: str
    question_id: str
    idea: str
    source: str
    card_id: str | None


class AreaResult(BaseModel):
    area: str
    name: str
    correct: int
    total: int


class TopicProgress(BaseModel):
    topic: str
    name: str
    correct: int
    total: int
    # Acerto no assunto antes e depois da sessão (última resposta de cada
    # questão); `before` é nulo quando foi a primeira vez no assunto.
    before: float | None
    after: float


class ResultResponse(BaseModel):
    session_id: str
    kind: str
    correct: int
    total: int
    minutes: int
    areas: list[AreaResult]
    retried: AreaResult | None
    errors: list[ErrorItem]
    estimate_before: float | None
    estimate_after: float | None
    highlight: str | None
    topics: list[TopicProgress] = []
    next: SuggestionOut | None = None


@router.post(
    "/sessions/{session_id}/finish", operation_id="finishExamSession", response_model=ResultResponse
)
def finish(session_id: str, user_id: CurrentUser, session: DbSession) -> ResultResponse:
    try:
        study = service.get_session(session, user_id, session_id)
    except service.SessionNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="session_not_found") from exc
    est = service.finish_session(session, study)
    session.commit()

    attempts = service.session_attempts(session, study)
    by_area: dict[str, list[int]] = {}
    retried = [0, 0]
    errors: list[ErrorItem] = []
    topic_right: Counter = Counter()
    for qid in study.question_ids:
        a = attempts.get(qid)
        q = session.get(ExamQuestion, qid)
        if a is None or q is None:
            continue
        if study.reasons.get(qid) == "retry":
            retried[0] += a.correct
            retried[1] += 1
        else:
            slot = by_area.setdefault(q.area, [0, 0])
            slot[0] += a.correct
            slot[1] += 1
        if a.correct and q.topic:
            topic_right[q.topic] += 1
        if not a.correct:
            front, _ = service.card_for(q)
            source = " · ".join(
                p for p in (taxonomy.AREAS[q.area], taxonomy.topic_name(q.topic)) if p
            )
            errors.append(
                ErrorItem(
                    attempt_id=a.id, question_id=q.id, idea=front, source=source, card_id=a.card_id
                )
            )

    highlight = None
    if topic_right:
        topic, n = topic_right.most_common(1)[0]
        if n >= 2:
            highlight = f"Acertou {n} de {taxonomy.topic_name(topic).split(':')[0].lower()}."
    total_ms = sum((a.elapsed_ms or 0) for a in attempts.values())
    goal = service.require_goal(session, user_id)
    in_session: dict[str, list[int]] = {}
    for qid in study.question_ids:
        a = attempts.get(qid)
        q = session.get(ExamQuestion, qid)
        if a is not None and q is not None and q.topic:
            slot = in_session.setdefault(q.topic, [0, 0])
            slot[0] += a.correct
            slot[1] += 1
    topic_list = sorted(in_session, key=lambda t: -in_session[t][1])[:4]
    before = service.topic_accuracy(session, goal, topic_list, before=study.created_at)
    after = service.topic_accuracy(session, goal, topic_list)
    progress = [
        TopicProgress(
            topic=t,
            name=taxonomy.topic_name(t),
            correct=in_session[t][0],
            total=in_session[t][1],
            before=round(before[t].acc, 2) if before.get(t) and before[t].n else None,
            after=round(after[t].acc, 2) if after.get(t) and after[t].n else 0.0,
        )
        for t in topic_list
    ]
    nxt = service.suggest(session, goal, avoid=set(in_session))
    return ResultResponse(
        topics=progress,
        next=SuggestionOut(**nxt) if nxt else None,
        session_id=study.id,
        kind=study.kind,
        correct=sum(1 for a in attempts.values() if a.correct),
        total=len(attempts),
        minutes=max(1, round(total_ms / 60000)) if total_ms else 0,
        areas=[
            AreaResult(area=k, name=taxonomy.AREAS[k], correct=v[0], total=v[1])
            for k, v in by_area.items()
        ],
        retried=AreaResult(
            area="retry", name="Erros para refazer", correct=retried[0], total=retried[1]
        )
        if retried[1]
        else None,
        errors=errors,
        estimate_before=study.estimate_before,
        estimate_after=est["weighted"],
        highlight=highlight,
    )


class CardToggleResponse(BaseModel):
    card_id: str | None


@router.delete(
    "/attempts/{attempt_id}/card",
    operation_id="removeExamErrorCard",
    response_model=CardToggleResponse,
)
def remove_card(attempt_id: str, identity: Identity, session: DbSession) -> CardToggleResponse:
    user_id, device_id = identity
    if not service.remove_error_card(session, user_id, device_id, attempt_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="attempt_not_found")
    session.commit()
    return CardToggleResponse(card_id=None)


@router.post(
    "/attempts/{attempt_id}/card",
    operation_id="restoreExamErrorCard",
    response_model=CardToggleResponse,
)
def restore_card(attempt_id: str, identity: Identity, session: DbSession) -> CardToggleResponse:
    user_id, device_id = identity
    card_id = service.restore_error_card(session, user_id, device_id, attempt_id)
    if card_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="attempt_not_found")
    session.commit()
    return CardToggleResponse(card_id=card_id)


# ---------------------------------------------------------------- raio-x


class ShareItem(BaseModel):
    key: str
    name: str
    share: float


class TopicItem(BaseModel):
    topic: str
    name: str
    subject: str
    presence: int
    share: float
    accuracy: float | None
    answered: int


class TrendItem(BaseModel):
    key: str
    name: str
    change: float


class ProfileResponse(BaseModel):
    exam: str
    exam_name: str = "Enem"
    window: int = 10
    first_year: int | None
    last_year: int | None
    editions: int
    questions: int
    classified: int
    pareto_topics: int
    pareto_share: float
    topics_total: int
    pareto_mastered: int
    subjects: list[ShareItem]
    areas: list[ShareItem]
    returns: list[TopicItem]
    formats: list[ShareItem]
    rising: list[TrendItem]
    falling: list[TrendItem]


@router.get("/profile", operation_id="getExamProfile", response_model=ProfileResponse)
def profile(user_id: CurrentUser, session: DbSession) -> ProfileResponse:
    goal = service.active_goal(session, user_id)
    exam = goal.exam if goal else "enem"
    p = service.exam_profile(session, exam)
    perf = service.performance(session, goal) if goal else {"topic": {}}
    n, total_topics, share = p.pareto()
    pareto_set = sorted(p.topic_count, key=lambda t: -p.topic_count[t])[:n]
    mastered = sum(
        1
        for t in pareto_set
        if (tl := perf["topic"].get(t))
        and tl.n >= service.MASTERY_MIN
        and tl.acc >= service.MASTERY_ACC
    )
    subj_total = sum(p.subject_count.values()) or 1
    topic_total = sum(p.topic_count.values()) or 1
    fmt_total = p.classified or 1
    returns = []
    for t in sorted(
        p.topic_presence, key=lambda t: (-p.topic_presence[t], -p.topic_count.get(t, 0))
    )[:8]:
        tl = perf["topic"].get(t)
        returns.append(
            TopicItem(
                topic=t,
                name=taxonomy.topic_name(t),
                subject=taxonomy.subject_name(taxonomy.topic_subject(t)),
                presence=p.topic_presence[t],
                share=round(100 * p.topic_count.get(t, 0) / topic_total, 1),
                accuracy=round(tl.acc, 2) if tl and tl.n else None,
                answered=tl.n if tl else 0,
            )
        )
    trends = [
        TrendItem(key=k, name=taxonomy.topic_name(k), change=v)
        for k, v in p.topic_trend.items()
        if p.topic_count.get(k, 0) >= 10
    ]
    return ProfileResponse(
        exam=exam,
        exam_name=taxonomy.EXAMS.get(exam, exam),
        window=p.window,
        first_year=p.years[0] if p.years else None,
        last_year=p.years[-1] if p.years else None,
        editions=len(p.editions or p.years),
        questions=p.total,
        classified=p.classified,
        pareto_topics=n,
        pareto_share=round(share * 100, 0),
        topics_total=total_topics,
        pareto_mastered=mastered,
        subjects=[
            ShareItem(key=s, name=taxonomy.subject_name(s), share=round(100 * c / subj_total, 1))
            for s, c in sorted(p.subject_count.items(), key=lambda kv: -kv[1])
        ],
        areas=[
            ShareItem(key=a, name=taxonomy.AREAS[a], share=round(100 * c / (p.total or 1), 1))
            for a, c in sorted(p.area_count.items(), key=lambda kv: -kv[1])
        ],
        returns=returns,
        formats=[
            ShareItem(key=f, name=taxonomy.FORMATS[f], share=round(100 * c / fmt_total, 0))
            for f, c in sorted(p.format_count.items(), key=lambda kv: -kv[1])
            if f in taxonomy.FORMATS
        ],
        rising=sorted([t for t in trends if t.change > 0.3], key=lambda t: -t.change)[:2],
        falling=sorted([t for t in trends if t.change < -0.3], key=lambda t: t.change)[:2],
    )


# ---------------------------------------------------------------- prontidão


class SeriesPoint(BaseModel):
    day: date
    value: float


class LossItem(BaseModel):
    topic: str
    name: str
    presence: int
    accuracy: float
    answered: int


class AreaScore(BaseModel):
    area: str
    name: str
    score: float | None
    answered: int
    # Em provas de pontos: o total de questões da área (o score é de acertos).
    max: int | None = None


class ReadinessResponse(BaseModel):
    course: CourseOut | None
    modality: str
    weighted: float | None
    cutoff: float | None
    areas: list[AreaScore]
    essay_estimate: float | None
    series: list[SeriesPoint]
    seconds_per_question: int | None
    losses: list[LossItem]
    answered: int
    method: str
    max: float | None = None
    hits: float | None = None
    hits_max: int | None = None


@router.get("/readiness", operation_id="getExamReadiness", response_model=ReadinessResponse)
def readiness(user_id: CurrentUser, session: DbSession) -> ReadinessResponse:
    goal = _goal_or_404(session, user_id)
    perf = service.performance(session, goal)
    est = service.estimate(session, goal, perf)
    p = service.exam_profile(session, goal.exam)
    losses = []
    for t, tl in perf["topic"].items():
        if tl.n < 2:
            continue
        presence = p.topic_presence.get(t, 0)
        losses.append((presence * (1 - tl.smoothed()), t, presence, tl))
    elapsed = session.execute(
        select(func.avg(QuestionAttempt.elapsed_ms)).where(
            QuestionAttempt.goal_id == goal.id, QuestionAttempt.elapsed_ms.is_not(None)
        )
    ).scalar_one_or_none()
    course = service.course_of(session, goal)
    return ReadinessResponse(
        course=_course(course),
        modality=goal.modality,
        weighted=est["weighted"],
        cutoff=service.cutoff_for(course, goal.modality),
        areas=[
            AreaScore(
                area=a,
                name=taxonomy.AREAS[a],
                score=est["areas"].get(a),
                answered=perf["area"].get(a, service.Tally()).n,
                max=est["area_max"].get(a),
            )
            for a in service.AREAS
        ],
        essay_estimate=goal.essay_estimate,
        series=[SeriesPoint(day=d, value=v) for d, v in service.estimate_series(session, goal)],
        seconds_per_question=round(elapsed / 1000) if elapsed else None,
        losses=[
            LossItem(
                topic=t,
                name=taxonomy.topic_name(t),
                presence=pr,
                accuracy=round(tl.acc, 2),
                answered=tl.n,
            )
            for _, t, pr, tl in sorted(losses, key=lambda x: -x[0])[:3]
        ],
        answered=est["answered"],
        method=est["method"],
        max=est["max"],
        hits=est["hits"],
        hits_max=est["hits_max"],
    )


# ---------------------------------------------------------------- assuntos


class TopicChoice(BaseModel):
    topic: str
    name: str
    presence: int
    total: int
    available: int
    answered: int
    accuracy: float | None


class SubjectChoice(BaseModel):
    subject: str
    name: str
    topics: list[TopicChoice]


class AreaChoice(BaseModel):
    area: str
    name: str
    subjects: list[SubjectChoice]


class TopicsResponse(BaseModel):
    areas: list[AreaChoice]
    editions: int = 10
    exam_name: str = "Enem"
    # Falso enquanto as questões ainda não têm assunto: a escolha fica vazia.
    ready: bool


@router.get("/topics", operation_id="listExamTopics", response_model=TopicsResponse)
def topics(user_id: CurrentUser, session: DbSession) -> TopicsResponse:
    goal = _goal_or_404(session, user_id)
    profile = service.exam_profile(session, goal.exam)
    avail = service.topic_availability(session, goal)
    perf = service.performance(session, goal)
    other = "espanhol" if goal.language == "ingles" else "ingles"
    areas = []
    for area in service.AREAS:
        subjects = []
        for subject, (s_area, s_name) in taxonomy.SUBJECTS.items():
            if s_area != area or subject == other:
                continue
            items = []
            for topic, (t_subject, t_name) in taxonomy.TOPICS.items():
                if t_subject != subject or topic not in avail:
                    continue
                t = perf["topic"].get(topic) or service.Tally()
                items.append(
                    TopicChoice(
                        topic=topic,
                        name=t_name,
                        presence=profile.topic_presence.get(topic, 0),
                        total=avail[topic]["total"],
                        available=avail[topic]["available"],
                        answered=t.n,
                        accuracy=round(t.acc, 2) if t.n else None,
                    )
                )
            if items:
                items.sort(key=lambda i: (-i.presence, -i.total))
                subjects.append(SubjectChoice(subject=subject, name=s_name, topics=items))
        if subjects:
            areas.append(AreaChoice(area=area, name=taxonomy.AREAS[area], subjects=subjects))
    return TopicsResponse(
        areas=areas,
        ready=bool(areas),
        editions=profile.window,
        exam_name=taxonomy.EXAMS.get(goal.exam, goal.exam),
    )
