"""Carteira de IA: créditos do plano (por mês) e créditos comprados (avulsos).

Regras, numa linguagem que cabe na tela da carteira:

* O plano com IA dá ``PLAN_MONTHLY`` créditos por mês. Renovam no dia 1º
  (horário de Brasília) e o que sobra não acumula.
* Créditos comprados não expiram. O gasto sai primeiro do plano, depois deles.
* 1 crédito por card gerado; +2 por página (``CREDITS_PER_PAGE``) de PDF ou
  foto lidas; 1 por pergunta no chat. Uma geração que falha não custa nada.

Cada uso é uma linha no extrato (``AiCreditEntry``). Uma geração *reserva* o
máximo que pode custar quando entra na fila e, ao terminar, troca a reserva
pelo valor real — ou a desfaz, se falhar. Assim o saldo nunca é gasto duas
vezes por duas gerações paralelas, e uma falha sempre devolve.

Os créditos do mês não são uma linha: o saldo do plano é o total do mês menos
o que se gastou nele. Não há rotina de recarga no dia 1º para esquecer de
rodar.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import AiCreditEntry, User

PLAN_MONTHLY = 1000  # plano com IA
ESSENTIAL_MONTHLY = 100  # plano Essencial
# O plano grátis: 20 créditos por mês, só para gerar de um assunto (tópico),
# e até 3 baralhos (os aplicativos fazem valer o limite de baralhos).
FREE_MONTHLY = 20
FREE_DECK_LIMIT = 3
FREE_SOURCES = ("topic",)
IA = "ia"
ESSENTIAL = "essencial"
FREE = "gratis"
ALLOWANCE = {IA: PLAN_MONTHLY, ESSENTIAL: ESSENTIAL_MONTHLY, FREE: FREE_MONTHLY}
# Ler é a parte cara: cada página de PDF ou foto custa mais que um card.
CREDITS_PER_PAGE = 2
CHAT_COST = 1
# A reserva de uma geração de PDF cobre a leitura do máximo de páginas (100).
PDF_HOLD_PAGES = 100
TZ = ZoneInfo("America/Sao_Paulo")

PLAN = "plan"
EXTRA = "extra"


class CreditsExhausted(Exception):
    def __init__(self, needed: int, available: int) -> None:
        super().__init__(f"needs {needed} credits, has {available}")
        self.needed = needed
        self.available = available


class PlanRequired(CreditsExhausted):
    """Sem plano com créditos e sem créditos comprados: a IA é dos planos pagos."""


class SourceRequiresPlan(Exception):
    """No plano grátis só se gera de um assunto: texto, PDF e foto são dos pagos."""


@dataclass(frozen=True)
class Wallet:
    tier: str
    has_plan: bool
    plan_total: int
    plan_used: int
    plan_left: int
    extra_left: int
    total_left: int
    renews_on: date


def period_key(at: datetime) -> str:
    local = at.astimezone(TZ)
    return f"{local.year:04d}-{local.month:02d}"


def renews_on(at: datetime) -> date:
    local = at.astimezone(TZ)
    return date(local.year + (local.month == 12), local.month % 12 + 1, 1)


def _active(until: datetime | None, at: datetime) -> bool:
    return bool(until and until > at)


def tier_of(user: User | None, at: datetime | None = None) -> str:
    """O plano da conta agora: com IA (pago ou cortesia), Essencial ou grátis."""
    at = at or datetime.now(UTC)
    if user is None:
        return FREE
    if _active(user.ai_plan_until, at) or _active(user.complimentary_until, at):
        return IA
    if _active(user.essential_until, at):
        return ESSENTIAL
    return FREE


def tier(session: Session, user_id: str, at: datetime | None = None) -> str:
    return tier_of(session.get(User, user_id), at)


def has_ai_plan(session: Session, user_id: str, at: datetime | None = None) -> bool:
    """Um plano que dá créditos todo mês (Essencial ou com IA)."""
    return ALLOWANCE[tier(session, user_id, at)] > 0


def generation_cost(cards: int, pages: int = 0) -> int:
    return max(0, cards) + max(0, pages) * CREDITS_PER_PAGE


def _hold_pages(source_type: str, page_ranges: list | None = None) -> int:
    if source_type == "photo":
        return 1
    if source_type != "pdf":
        return 0
    if page_ranges:
        pages = sum(max(0, int(b) - int(a) + 1) for a, b in page_ranges)
        return min(pages, PDF_HOLD_PAGES) or PDF_HOLD_PAGES
    return PDF_HOLD_PAGES


def hold_for_generation(
    source_type: str, requested_count: int, page_ranges: list | None = None
) -> int:
    return generation_cost(requested_count, _hold_pages(source_type, page_ranges))


def required_for_generation(source_type: str, page_ranges: list | None = None) -> int:
    """O que precisa haver de saldo para gerar: só a leitura (PDF ou foto),
    que é a parte cara. Os cards em si não travam ninguém: o que passar do
    saldo sai de graça."""
    return generation_cost(0, _hold_pages(source_type, page_ranges))


def _sum(session: Session, user_id: str, *conds) -> int:
    value = session.execute(
        select(func.coalesce(func.sum(AiCreditEntry.delta), 0)).where(
            AiCreditEntry.user_id == user_id, AiCreditEntry.state != "void", *conds
        )
    ).scalar_one()
    return int(value)


def wallet(session: Session, user_id: str, at: datetime | None = None) -> Wallet:
    at = at or datetime.now(UTC)
    current = tier(session, user_id, at)
    total = ALLOWANCE[current]
    plan = total > 0
    spent = -_sum(
        session,
        user_id,
        AiCreditEntry.source == PLAN,
        AiCreditEntry.period_key == period_key(at),
    )
    plan_left = max(0, total - spent)
    extra_left = max(0, _sum(session, user_id, AiCreditEntry.source == EXTRA))
    return Wallet(
        tier=current,
        has_plan=plan,
        plan_total=total,
        plan_used=min(spent, total) if plan else spent,
        plan_left=plan_left,
        extra_left=extra_left,
        total_left=plan_left + extra_left,
        renews_on=renews_on(at),
    )


def _lock(session: Session, user_id: str) -> None:
    # Duas gerações ao mesmo tempo não podem gastar o mesmo saldo.
    session.execute(select(User.id).where(User.id == user_id).with_for_update())


def _spend(
    session: Session,
    user_id: str,
    amount: int,
    *,
    kind: str,
    ref: str,
    note: str,
    state: str,
    at: datetime,
    force: bool = False,
) -> None:
    w = wallet(session, user_id, at)
    if amount > w.total_left and not force:
        if not w.has_plan and w.extra_left == 0:
            raise PlanRequired(amount, 0)
        raise CreditsExhausted(amount, w.total_left)
    from_plan = min(amount, w.plan_left)
    from_extra = amount - from_plan
    for source, value in ((PLAN, from_plan), (EXTRA, from_extra)):
        if value <= 0:
            continue
        session.add(
            AiCreditEntry(
                id=secrets.token_hex(18),
                user_id=user_id,
                source=source,
                period_key=period_key(at) if source == PLAN else "",
                delta=-value,
                kind=kind,
                ref=ref,
                note=note[:160],
                state=state,
                created_at=at,
            )
        )
    session.flush()


def hold(
    session: Session,
    user_id: str,
    amount: int,
    *,
    kind: str,
    ref: str,
    note: str,
    at: datetime | None = None,
    required: int | None = None,
) -> None:
    """Reserva o máximo que um uso pode custar. Levanta CreditsExhausted.

    Com ``required``, a reserva é parcial: basta haver ``required`` de saldo
    (e um plano, ou créditos comprados); reserva-se o que houver até
    ``amount``, e o que passar disso não é cobrado."""
    at = at or datetime.now(UTC)
    _lock(session, user_id)
    if required is not None:
        w = wallet(session, user_id, at)
        if not w.has_plan and w.extra_left == 0:
            raise PlanRequired(max(required, 1), 0)
        if w.total_left < required:
            raise CreditsExhausted(required, w.total_left)
        amount = min(amount, w.total_left)
        if amount <= 0:
            return
    _spend(session, user_id, amount, kind=kind, ref=ref, note=note, state="held", at=at)


def settle(
    session: Session, user_id: str, ref: str, actual: int, *, at: datetime | None = None
) -> int:
    """Troca a reserva pelo valor real (nunca acima do reservado). Devolve o cobrado."""
    at = at or datetime.now(UTC)
    _lock(session, user_id)
    held = (
        session.execute(
            select(AiCreditEntry).where(
                AiCreditEntry.user_id == user_id,
                AiCreditEntry.ref == ref,
                AiCreditEntry.state == "held",
            )
        )
        .scalars()
        .all()
    )
    if not held:
        return 0
    reserved = -sum(e.delta for e in held)
    kind, note = held[0].kind, held[0].note
    for entry in held:
        entry.state = "void"
    session.flush()
    charged = max(0, min(actual, reserved))
    if charged:
        _spend(
            session,
            user_id,
            charged,
            kind=kind,
            ref=ref,
            note=note,
            state="final",
            at=at,
            force=True,
        )
    return charged


def release(session: Session, user_id: str, ref: str) -> None:
    """Desfaz a reserva de um uso que falhou: o saldo volta inteiro."""
    session.execute(
        update(AiCreditEntry)
        .where(
            AiCreditEntry.user_id == user_id,
            AiCreditEntry.ref == ref,
            AiCreditEntry.state == "held",
        )
        .values(state="void")
    )
    session.flush()


def grant_extra(
    session: Session,
    user_id: str,
    amount: int,
    *,
    ref: str,
    note: str,
    at: datetime | None = None,
    kind: str = "purchase",
) -> bool:
    """Créditos comprados (ou devolvidos por um admin, ``kind="adjustment"``).
    Idempotente pelo ``ref``: um aviso repetido do provedor não soma duas
    vezes. Devolve se creditou agora."""
    at = at or datetime.now(UTC)
    exists = session.execute(
        select(AiCreditEntry.id).where(
            AiCreditEntry.user_id == user_id,
            AiCreditEntry.ref == ref,
            AiCreditEntry.kind == kind,
        )
    ).first()
    if exists:
        return False
    session.add(
        AiCreditEntry(
            id=secrets.token_hex(18),
            user_id=user_id,
            source=EXTRA,
            period_key="",
            delta=amount,
            kind=kind,
            ref=ref,
            note=note[:160],
            state="final",
            created_at=at,
        )
    )
    session.flush()
    return True


def take_back(
    session: Session,
    user_id: str,
    amount: int,
    *,
    ref: str,
    note: str,
    at: datetime | None = None,
) -> int:
    """Reembolso de um pacote: tira de volta os créditos daquela compra, até o
    que ainda resta de comprados (o que já foi gasto não fica negativo).
    Idempotente pelo ``ref``. Devolve quanto tirou agora."""
    at = at or datetime.now(UTC)
    exists = session.execute(
        select(AiCreditEntry.id).where(
            AiCreditEntry.user_id == user_id,
            AiCreditEntry.ref == ref,
            AiCreditEntry.kind == "refund",
        )
    ).first()
    if exists:
        return 0
    _lock(session, user_id)
    available = max(0, _sum(session, user_id, AiCreditEntry.source == EXTRA))
    taken = min(max(0, amount), available)
    session.add(
        AiCreditEntry(
            id=secrets.token_hex(18),
            user_id=user_id,
            source=EXTRA,
            period_key="",
            delta=-taken,
            kind="refund",
            ref=ref,
            note=note[:160],
            state="final",
            created_at=at,
        )
    )
    session.flush()
    return taken


def history(session: Session, user_id: str, limit: int = 40) -> list[AiCreditEntry]:
    """O extrato: o que já foi cobrado ou creditado (reservas em andamento
    aparecem como 'em andamento'), mais recente primeiro. As duas linhas de
    um mesmo uso (plano + avulso) chegam separadas; a tela soma por ``ref``."""
    return list(
        session.execute(
            select(AiCreditEntry)
            .where(AiCreditEntry.user_id == user_id, AiCreditEntry.state != "void")
            .order_by(AiCreditEntry.created_at.desc())
            .limit(limit)
        ).scalars()
    )
