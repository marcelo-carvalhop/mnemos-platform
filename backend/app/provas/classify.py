"""Classificação das questões com o modelo: matéria, assunto, formato,
explicação, pegadinha e o card do erro.

Roda fora do caminho de quem estuda — uma vez por questão, com resultado
guardado na própria questão e servido a todo mundo. Por isso pode usar o
melhor modelo e a API de lotes (metade do preço): o custo não cresce com o
número de pessoas.

O gabarito vai no pedido. O modelo explica por que a alternativa oficial está
certa; não decide qual é. Se achar que o gabarito não fecha, marca a questão
para revisão (`valid: false`) em vez de "corrigir" o Inep.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from datetime import UTC, datetime

import anthropic
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ExamQuestion
from app.provas import taxonomy
from app.provas.importers import repo_url

logger = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
EFFORT = "medium"
MAX_TOKENS = 6000

SYSTEM = """Você organiza questões do Enem para um app de estudo em português do Brasil.

Para cada questão você recebe o texto, as alternativas e o GABARITO OFICIAL.
Devolva só o JSON pedido:

- subject e topic: escolha da lista dada, o assunto principal que a questão cobra.
- formats: um ou dois de: dia-a-dia (parte de uma situação real), grafico-tabela
  (precisa ler gráfico, tabela ou mapa), texto-longo (texto-base longo para
  interpretar), conceito-direto (pergunta o conceito sem rodeio), imagem-charge
  (charge, foto, obra de arte, tirinha), calculo (conta em várias etapas).
- explanation: por que a alternativa do gabarito está certa, em 2 ou 3 frases
  curtas, no máximo 450 caracteres. Linguagem simples, para quem errou. Mostre a
  conta ou o raciocínio que resolve, não repita o enunciado.
- trap: a alternativa errada mais tentadora e por que ela engana, em uma frase
  de no máximo 200 caracteres. Comece pela letra, por exemplo "B: ...".
- card_front: uma pergunta de flashcard sobre a ideia que resolve a questão
  (não sobre a questão em si), no máximo 110 caracteres.
- card_back: a resposta do flashcard, no máximo 220 caracteres.
- valid: false só se a questão estiver incompleta (falta texto ou imagem que a
  resolve) ou se o gabarito oficial não fechar com o enunciado. Nesse caso
  explique em issue. Nunca troque o gabarito.

Não invente dados que não estão na questão. Não use markdown."""


def _schema(area: str) -> dict:
    subjects = [s for s, (a, _) in taxonomy.SUBJECTS.items() if a == area]
    topics = [t for t, (s, _) in taxonomy.TOPICS.items() if s in subjects]
    return {
        "type": "object",
        "properties": {
            "subject": {"type": "string", "enum": subjects},
            "topic": {"type": "string", "enum": topics},
            "formats": {
                "type": "array",
                "items": {"type": "string", "enum": list(taxonomy.FORMATS)},
            },
            "explanation": {"type": "string"},
            "trap": {"type": "string"},
            "card_front": {"type": "string"},
            "card_back": {"type": "string"},
            "valid": {"type": "boolean"},
            "issue": {"type": "string"},
        },
        "required": [
            "subject",
            "topic",
            "formats",
            "explanation",
            "trap",
            "card_front",
            "card_back",
            "valid",
            "issue",
        ],
        "additionalProperties": False,
    }


def public_image(url: str | None) -> str | None:
    """A URL que o modelo consegue abrir. As imagens espelhadas em /media
    vieram do enem.dev com o mesmo caminho."""
    if not url:
        return None
    prefix = get_settings().media_url_prefix.rstrip("/") + "/enem/"
    if url.startswith(prefix):
        url = "https://enem.dev/" + url[len(prefix) :]
    return repo_url(url) if url.startswith("http") else None


def _topics_text(area: str) -> str:
    lines = []
    for s, (a, name) in taxonomy.SUBJECTS.items():
        if a != area:
            continue
        topics = [f"{t} ({n})" for t, (ts, n) in taxonomy.TOPICS.items() if ts == s]
        lines.append(f"{s} — {name}: " + "; ".join(topics))
    return "\n".join(lines)


def build_content(q: ExamQuestion) -> list[dict]:
    import re

    content: list[dict] = []
    text_parts = []
    context = q.context or ""
    for url in re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", context):
        if u := public_image(url):
            content.append({"type": "image", "source": {"type": "url", "url": u}})
    context = re.sub(r"!\[[^\]]*\]\([^)]*\)", "[imagem acima]", context)
    text_parts.append(f"Enem {q.year}, questão {q.number}. Área: {taxonomy.AREAS[q.area]}.")
    if q.language:
        text_parts.append(f"Língua estrangeira: {q.language}.")
    text_parts.append("\nAssuntos possíveis:\n" + _topics_text(q.area))
    if context.strip():
        text_parts.append("\nTexto-base:\n" + context.strip())
    if q.stem:
        text_parts.append("\nEnunciado:\n" + q.stem)
    text_parts.append("\nAlternativas:")
    for alt in q.alternatives:
        if alt.get("image") and (u := public_image(alt["image"])):
            content.append({"type": "image", "source": {"type": "url", "url": u}})
            text_parts.append(
                f"{alt['letter']}) [imagem da alternativa {alt['letter']}]"
                + (f" {alt['text']}" if alt.get("text") else "")
            )
        else:
            text_parts.append(f"{alt['letter']}) {alt.get('text') or ''}")
    text_parts.append(f"\nGABARITO OFICIAL: {q.answer}")
    content.append({"type": "text", "text": "\n".join(text_parts)})
    return content


def request_params(q: ExamQuestion) -> dict:
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        # O prefixo fixo vai em cache: é igual para todas as questões.
        "system": [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        "output_config": {
            "effort": EFFORT,
            "format": {"type": "json_schema", "schema": _schema(q.area)},
        },
        "messages": [{"role": "user", "content": build_content(q)}],
    }


def apply_result(q: ExamQuestion, data: dict, now: datetime | None = None) -> None:
    subject = data.get("subject")
    topic = data.get("topic")
    if subject in taxonomy.SUBJECTS and taxonomy.subject_area(subject) == q.area:
        # A matéria da língua estrangeira é a da própria questão. Uma questão
        # de língua que veio sem a marca (acontece nas provas antigas) ganha a
        # marca aqui, para não cair na sessão de quem fez a outra língua.
        if q.language is None and subject in ("ingles", "espanhol"):
            q.language = subject
        q.subject = q.language or subject
    if topic in taxonomy.TOPICS and taxonomy.topic_subject(topic) in taxonomy.SUBJECTS:
        q.topic = topic
    q.formats = [f for f in data.get("formats") or [] if f in taxonomy.FORMATS][:2]
    q.explanation = (data.get("explanation") or "").strip()[:700] or None
    q.trap = (data.get("trap") or "").strip()[:300] or None
    q.card_front = (data.get("card_front") or "").strip()[:200] or None
    q.card_back = (data.get("card_back") or "").strip()[:300] or None
    if data.get("valid") is False:
        q.active = False
        logger.warning("question %s flagged: %s", q.id, data.get("issue"))
    elif data.get("reactivate") is True:
        # A revisão (segunda opinião) concluiu que a questão está boa.
        q.active = True
    q.classified_at = now or datetime.now(UTC)


def _parse(message) -> dict | None:
    text = next((b.text for b in message.content if getattr(b, "type", "") == "text"), None)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def pending(
    session: Session, *, limit: int | None = None, years: Iterable[int] | None = None
) -> list[ExamQuestion]:
    stmt = select(ExamQuestion).where(
        ExamQuestion.classified_at.is_(None), ExamQuestion.origin == "official"
    )
    if years:
        stmt = stmt.where(ExamQuestion.year.in_(list(years)))
    stmt = stmt.order_by(ExamQuestion.year.desc(), ExamQuestion.number)
    if limit:
        stmt = stmt.limit(limit)
    return list(session.execute(stmt).scalars())


def client() -> anthropic.Anthropic:
    key = get_settings().anthropic_api_key
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY não configurada")
    return anthropic.Anthropic(api_key=key)


def classify_now(session: Session, questions: list[ExamQuestion]) -> dict[str, int]:
    """Uma a uma, na hora. Para amostras e para conferir o prompt."""
    c = client()
    stats = {"ok": 0, "failed": 0, "flagged": 0, "tokens_in": 0, "tokens_out": 0}
    for q in questions:
        try:
            msg = c.messages.create(**request_params(q))
        except anthropic.APIError as exc:
            logger.warning("question %s: %s", q.id, exc)
            stats["failed"] += 1
            continue
        stats["tokens_in"] += (
            msg.usage.input_tokens
            + (msg.usage.cache_read_input_tokens or 0)
            + (msg.usage.cache_creation_input_tokens or 0)
        )
        stats["tokens_out"] += msg.usage.output_tokens
        data = _parse(msg)
        if data is None:
            stats["failed"] += 1
            continue
        apply_result(q, data)
        stats["flagged"] += not q.active
        stats["ok"] += 1
        session.commit()
    return stats


def submit_batch(questions: list[ExamQuestion]) -> str:
    c = client()
    batch = c.messages.batches.create(
        requests=[{"custom_id": q.id, "params": request_params(q)} for q in questions]
    )
    return batch.id


def collect_batch(session: Session, batch_id: str) -> dict[str, int] | None:
    """None enquanto o lote não terminou."""
    c = client()
    batch = c.messages.batches.retrieve(batch_id)
    if batch.processing_status != "ended":
        return None
    stats = {"ok": 0, "failed": 0, "flagged": 0}
    for item in c.messages.batches.results(batch_id):
        q = session.get(ExamQuestion, item.custom_id)
        if q is None:
            continue
        if item.result.type != "succeeded":
            stats["failed"] += 1
            continue
        data = _parse(item.result.message)
        if data is None:
            stats["failed"] += 1
            continue
        apply_result(q, data)
        stats["flagged"] += not q.active
        stats["ok"] += 1
    session.commit()
    return stats


def apply_file(session: Session, path: str) -> dict[str, int]:
    """Aplica resultados feitos fora daqui (o Claude Code local, por exemplo):
    um JSON `{"results": [{id, subject, topic, ...}]}` ou uma pasta deles."""
    import pathlib

    target = pathlib.Path(path)
    files = sorted(target.glob("*.json")) if target.is_dir() else [target]
    stats = {"ok": 0, "missing": 0, "flagged": 0}
    for f in files:
        for data in json.loads(f.read_text(encoding="utf-8")).get("results") or []:
            q = session.get(ExamQuestion, data.get("id") or "")
            if q is None:
                stats["missing"] += 1
                continue
            apply_result(q, data)
            stats["flagged"] += not q.active
            stats["ok"] += 1
    session.commit()
    return stats
