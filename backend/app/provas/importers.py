"""Importação do conteúdo: questões do Enem e catálogo de cursos do Sisu.

As duas fontes são públicas e versionadas fora daqui:

* Questões: a API do enem.dev (provas de 2009 a 2023, com gabarito e imagens),
  montada a partir das provas que o Inep publica.
* Cursos: o `grades.csv` do projeto sisu-data, raspado da API do Sisu — pesos
  por área, notas mínimas e nota de corte por modalidade.

Rodar de novo é seguro: tudo é upsert pela chave estável, e a classificação
(assunto, explicação) de uma questão já classificada é preservada.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
import time
import unicodedata
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ExamQuestion, SisuCourse
from app.provas.taxonomy import default_subject

logger = logging.getLogger(__name__)

ENEM_API = "https://api.enem.dev/v1"
# Os mesmos dados da API, como arquivos no repositório do projeto (GPL-2.0,
# dados públicos do Inep). Sem o limite de pedidos da API, e fixado num commit.
ENEM_REPO = (
    "https://raw.githubusercontent.com/yunger7/enem-api/"
    "938c56fbd3b391e03d93316c920a90c3e54842e5/public"
)


def repo_url(url: str) -> str:
    """A imagem do enem.dev no repositório (mesmo caminho)."""
    if url.startswith("https://enem.dev/"):
        return f"{ENEM_REPO}/{url[len('https://enem.dev/') :]}"
    return url


# Fixado num commit: os dados não mudam por baixo de uma importação.
SISU_GRADES_URL = (
    "https://raw.githubusercontent.com/maiakanegae/sisu-data/"
    "308fe33838aecf22634de68c52d8b05d9434bd40/data/{year}/scraping/grades.csv"
)

_AREA = {
    "linguagens": "linguagens",
    "ciencias-humanas": "humanas",
    "ciencias-natureza": "natureza",
    "matematica": "matematica",
}


def normalize(text: str) -> str:
    """Minúsculas e sem acento: a busca acha "engenharia civil ufmg" do jeito
    que a pessoa digita."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize(text)).strip("-")


# ---------------------------------------------------------------- Sisu


def _num(value: str) -> float:
    value = (value or "").strip()
    if not value:
        return 0.0
    return float(value)


def parse_sisu_rows(rows: Iterable[list[str]], year: int) -> list[dict]:
    """Uma linha do `grades.csv` vira um curso.

    Colunas (ver src/data/grades.py do sisu-data): código, curso, grau, turno,
    vagas, campus, cidade, UF, instituição, sigla, pesos CN/CH/L/M/R, mínimos
    CN/CH/L/M/R, média mínima, e depois blocos de 5 por modalidade: nome,
    vagas, nota de corte, bônus, data.
    """
    courses: dict[str, dict] = {}
    for row in rows:
        if len(row) < 21:
            continue
        code, name, degree, shift, seats, campus, city, state, inst, short = (
            c.strip() for c in row[:10]
        )
        weights = dict(
            zip(
                ("natureza", "humanas", "linguagens", "matematica", "redacao"),
                (_num(v) for v in row[10:15]),
                strict=True,
            )
        )
        minimums = dict(
            zip(
                ("natureza", "humanas", "linguagens", "matematica", "redacao", "media"),
                (_num(v) for v in row[15:21]),
                strict=True,
            )
        )
        detail = []
        rest = row[21:]
        for i in range(0, len(rest) - 4, 5):
            label, vagas, cutoff = rest[i].strip(), rest[i + 1], rest[i + 2]
            try:
                detail.append(
                    {"label": label, "seats": int(_num(vagas)), "cutoff": round(_num(cutoff), 2)}
                )
            except ValueError:
                continue
        ampla = next((d["cutoff"] for d in detail if d["label"].lower().startswith("ampla")), None)
        quotas = [
            d["cutoff"]
            for d in detail
            if not d["label"].lower().startswith("ampla") and d["cutoff"] > 0
        ]
        cutoffs = {}
        if ampla:
            cutoffs["ampla"] = ampla
        if quotas:
            cutoffs["cotas"] = min(quotas)

        course_id = "-".join(_slug(p) for p in (short, campus, name, degree, shift))[:160]
        courses[course_id] = {
            "id": course_id,
            "sisu_year": year,
            "sisu_code": code,
            "institution": inst,
            "institution_short": short,
            "campus": campus,
            "city": city,
            "state": state,
            "name": name.title() if name.isupper() else name,
            "degree": degree,
            "shift": shift,
            "seats": int(_num(seats)),
            "weights": weights,
            "minimums": minimums,
            "cutoffs": cutoffs,
            "cutoffs_detail": detail,
            "search": normalize(f"{name} {short} {inst} {city} {state} {campus} {degree} {shift}"),
        }
    return list(courses.values())


# Cursos que não entram pelo Sisu, com a 1ª fase objetiva parecida com o Enem
# (por área, 5 alternativas). Os pesos vêm do edital; a 2ª fase escrita fica
# de fora, como no resto do módulo. Revisar a cada edital novo.
EXTRA_COURSES: list[dict] = [
    {
        "id": "unit-campus-farolandia-medicina-bacharelado-integral",
        "sisu_year": 2027,
        "sisu_code": "psum-2027-1",
        "institution": "Universidade Tiradentes",
        "institution_short": "Unit",
        "campus": "Campus Farolândia",
        "city": "Aracaju",
        "state": "SE",
        "name": "Medicina",
        "degree": "Bacharelado",
        "shift": "Integral",
        "seats": 130,
        # Edital do PSUM 2027.1, item 3.2.1: acertos × peso por área.
        "weights": {
            "natureza": 4.0,
            "humanas": 1.0,
            "linguagens": 2.0,
            "matematica": 1.0,
            "redacao": 0.0,
        },
        "minimums": {},
        "cutoffs": {},
        "cutoffs_detail": [],
        "admission": "vestibular",
        "exam": "psum",
        "admission_note": (
            "Vestibular próprio da Unit (PSUM), não usa o Sisu. A 1ª fase é uma prova "
            "objetiva de 5 alternativas nas 4 áreas do Enem, com pesos Natureza 4, "
            "Linguagens 2, Humanas 1 e Matemática 1 — é para ela que o plano treina. "
            "As questões são das provas anteriores do PSUM, com o gabarito oficial, "
            "completadas por questões do Enem. A 2ª fase (5 questões discursivas de "
            "Natureza e redação) fica fora do Mnemos por enquanto."
        ),
    },
]


def import_extra(session: Session) -> int:
    rows = []
    for c in EXTRA_COURSES:
        row = dict(c)
        row["search"] = normalize(
            f"{c['name']} {c['institution_short']} {c['institution']} {c['city']} {c['state']} "
            f"{c['campus']} {c['degree']} {c['shift']} vestibular proprio"
        )
        rows.append(row)
    return upsert_courses(session, rows)


def import_prepared(session: Session, rows: list[dict]) -> int:
    """Questões já montadas e classificadas fora daqui (o PSUM da Unit, lido
    dos cadernos): grava tudo, inclusive a classificação."""
    now = datetime.now(UTC)
    for r in rows:
        r.setdefault("imported_at", now)
        r.setdefault("classified_at", now)
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault(tuple(sorted(r)), []).append(r)
    for chunk in groups.values():
        stmt = pg_insert(ExamQuestion).values(chunk)
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"], set_={k: stmt.excluded[k] for k in chunk[0] if k != "id"}
        )
        session.execute(stmt)
    session.flush()
    return len(rows)


def upsert_courses(session: Session, courses: list[dict]) -> int:
    for start in range(0, len(courses), 500):
        chunk = courses[start : start + 500]
        stmt = pg_insert(SisuCourse).values(chunk)
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={k: stmt.excluded[k] for k in chunk[0] if k != "id"},
        )
        session.execute(stmt)
    session.flush()
    return len(courses)


def import_sisu(session: Session, year: int = 2025, *, text: str | None = None) -> int:
    if text is None:
        response = httpx.get(SISU_GRADES_URL.format(year=year), timeout=120, follow_redirects=True)
        response.raise_for_status()
        text = response.text
    rows = csv.reader(io.StringIO(text), delimiter=";", quotechar='"')
    return upsert_courses(session, parse_sisu_rows(rows, year))


# ---------------------------------------------------------------- Enem


_IMAGE = re.compile(r"!\[[^\]]*\]\((https?://[^)\s]+)\)")


def _mirror(client: httpx.Client | None, url: str | None) -> str | None:
    """Baixa a imagem para o volume de mídia e devolve a URL local.

    Sem cliente (testes, ou `--no-images`) a URL original fica. Uma imagem que
    não baixa também fica com a original: melhor um link externo do que uma
    questão sem o gráfico.
    """
    if not url or client is None:
        return url
    settings = get_settings()
    path = urlparse(url).path.lstrip("/")
    target = Path(settings.media_dir) / "enem" / path
    local = f"{settings.media_url_prefix}/enem/{path}"
    if target.exists() and target.stat().st_size > 0:
        return local
    try:
        response = client.get(repo_url(url), timeout=60)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("image %s not mirrored: %s", url, exc)
        return url
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(response.content)
    os.replace(tmp, target)
    return local


def enem_area(year: int, number: int) -> str | None:
    """A área pelo número da questão, que o Inep fixa por ano.

    O rótulo `discipline` do enem.dev erra em algumas questões (em 2023, há
    "humanas" na 30 e na 154). A ordem dos cadernos não erra: desde 2017 o
    1º dia é Linguagens (1–45) e Humanas (46–90), o 2º é Natureza (91–135) e
    Matemática (136–180); até 2016 o 1º dia era Humanas e Natureza e o 2º,
    Linguagens e Matemática.
    """
    if not 1 <= number <= 180:
        return None
    order = (
        ("linguagens", "humanas", "natureza", "matematica")
        if year >= 2017
        else ("humanas", "natureza", "linguagens", "matematica")
    )
    return order[(number - 1) // 45]


def parse_enem_question(raw: dict, client: httpx.Client | None = None) -> dict | None:
    area = enem_area(int(raw.get("year") or 0), int(raw.get("index") or 0)) or _AREA.get(
        raw.get("discipline") or ""
    )
    answer = (raw.get("correctAlternative") or "").strip().upper()
    alternatives_raw = raw.get("alternatives") or []
    if not area or answer not in "ABCDE" or len(alternatives_raw) != 5:
        return None

    context = raw.get("context")
    if context:
        context = _IMAGE.sub(lambda m: f"![]({_mirror(client, m.group(1))})", context)

    alternatives = []
    for alt in alternatives_raw:
        text = (alt.get("text") or "").strip() or None
        image = _mirror(client, alt.get("file"))
        if not text and not image:
            return None
        alternatives.append({"letter": alt["letter"], "text": text, "image": image})

    language = raw.get("language")
    year = int(raw["year"])
    number = int(raw["index"])
    qid = f"enem-{year}-{number}" + (f"-{language}" if language else "")
    return {
        "id": qid,
        "exam": "enem",
        "year": year,
        "number": number,
        "kind": "multiple_choice",
        "origin": "official",
        "based_on": [],
        "area": area,
        "language": language,
        "subject": default_subject(area, language),
        "context": context,
        "stem": (raw.get("alternativesIntroduction") or "").strip() or None,
        "alternatives": alternatives,
        "answer": answer,
        "source": "enem.dev",
        "imported_at": datetime.now(UTC),
    }


# O que a importação reescreve. Assunto, explicação e card vêm da
# classificação e não são tocados por uma importação de novo.
_CONTENT = (
    "year",
    "number",
    "area",
    "language",
    "context",
    "stem",
    "alternatives",
    "answer",
    "source",
)


def upsert_questions(session: Session, questions: list[dict]) -> int:
    if not questions:
        return 0
    # Um INSERT de várias linhas exige as mesmas colunas em todas.
    groups: dict[tuple, list[dict]] = {}
    for q in questions:
        groups.setdefault(tuple(sorted(q)), []).append(q)
    for rows in groups.values():
        stmt = pg_insert(ExamQuestion).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"], set_={k: stmt.excluded[k] for k in _CONTENT}
        )
        session.execute(stmt)
    session.flush()
    return len(questions)


def _get(http: httpx.Client, url: str, params: dict) -> httpx.Response:
    """GET com espera quando a API pede calma (429): é um serviço comunitário,
    e a importação não tem pressa."""
    for attempt in range(8):
        response = http.get(url, params=params, timeout=60)
        if response.status_code != 429:
            response.raise_for_status()
            time.sleep(0.4)
            return response
        wait = float(response.headers.get("Retry-After") or 0) or min(60, 5 * 2**attempt)
        logger.info("enem.dev pediu para esperar %.0fs", wait)
        time.sleep(wait)
    response.raise_for_status()
    return response


def _fetch_pages(http: httpx.Client, year: int, language: str | None) -> list[dict]:
    out: list[dict] = []
    offset = 0
    params: dict = {"limit": 50}
    if language:
        params["language"] = language
    while True:
        response = _get(http, f"{ENEM_API}/exams/{year}/questions", {**params, "offset": offset})
        body = response.json()
        out.extend(body.get("questions") or [])
        if not body.get("metadata", {}).get("hasMore"):
            return out
        offset += 50


def fetch_enem_year_repo(year: int, http: httpx.Client) -> list[dict]:
    """A prova inteira a partir dos arquivos do repositório: o índice do ano
    lista as questões (com a língua) e cada uma tem o seu details.json."""
    index = http.get(f"{ENEM_REPO}/{year}/details.json", timeout=60)
    index.raise_for_status()
    out: list[dict] = []
    for entry in index.json().get("questions") or []:
        folder = str(entry["index"]) + (f"-{entry['language']}" if entry.get("language") else "")
        response = http.get(f"{ENEM_REPO}/{year}/questions/{folder}/details.json", timeout=60)
        if response.status_code == 404:
            logger.warning("enem %s questão %s sem arquivo", year, folder)
            continue
        response.raise_for_status()
        out.append(response.json())
    return out


def fetch_enem_year(year: int, http: httpx.Client) -> list[dict]:
    """A prova inteira com as duas línguas estrangeiras. Sem `language` a API
    devolve só a versão em espanhol das cinco questões de língua; as de inglês
    vêm num pedido à parte."""
    out = _fetch_pages(http, year, None)
    try:
        english = _fetch_pages(http, year, "ingles")
    except httpx.HTTPStatusError as exc:
        # 2009 não teve língua estrangeira: a API recusa o filtro.
        if exc.response.status_code != 400:
            raise
        english = []
    out += [q for q in english if q.get("language") == "ingles"]
    return out


def import_enem(session: Session, years: Iterable[int], *, images: bool = True) -> dict[int, int]:
    done: dict[int, int] = {}
    with httpx.Client(headers={"User-Agent": "mnemos-importer"}, follow_redirects=True) as http:
        for year in years:
            try:
                raws = fetch_enem_year_repo(year, http)
            except httpx.HTTPError as exc:
                logger.warning("enem %s não importado: %s", year, exc)
                continue
            # A paginação do enem.dev repete a questão da borda de cada página
            # (50, 100, 150): fica uma por id.
            parsed: dict[str, dict] = {}
            for raw in raws:
                q = parse_enem_question(raw, http if images else None)
                if q is not None:
                    parsed[q["id"]] = q
            done[year] = upsert_questions(session, list(parsed.values()))
            session.commit()
            logger.info("enem %s: %s questões", year, done[year])
    return done


def existing_ids(session: Session) -> set[str]:
    return set(session.execute(select(ExamQuestion.id)).scalars())
