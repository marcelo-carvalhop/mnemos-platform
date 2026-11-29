"""Carteira de IA: créditos do plano (por mês) e créditos comprados (avulsos).

Regras, numa linguagem que cabe na tela da carteira:

* O plano com IA dá ``PLAN_MONTHLY`` créditos por mês. Renovam no dia 1º
  (horário de Brasília) e o que sobra não acumula.
* Créditos comprados não expiram. O gasto sai primeiro do plano, depois deles.
* 1 crédito por card gerado; +1 a cada ``PAGES_PER_CREDIT`` páginas de PDF ou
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

import math
import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import AiCreditEntry, User
from app.quota import service as quota

PLAN_MONTHLY = 500
PAGES_PER_CREDIT = 10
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


@dataclass(frozen=True)
class Wallet:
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


def has_ai_plan(session: Session, user_id: str, at: datetime | None = None) -> bool:
    """No beta, toda conta com e-mail tem o plano com IA. Depois, quem assina."""
    if quota.plan_for(session, user_id) == quota.BETA:
        return True
    user = session.get(User, user_id)
    until = getattr(user, "ai_plan_until", None) if user else None
    return bool(until and until > (at or datetime.now(UTC)))


def generation_cost(cards: int, pages: int = 0) -> int:
    return max(0, cards) + (math.ceil(pages / PAGES_PER_CREDIT) if pages > 0 else 0)


def hold_for_generation(source_type: str, requested_count: int) -> int:
    pages = PDF_HOLD_PAGES if source_type == "pdf" else (1 if source_type == "photo" else 0)
    return generation_cost(requested_count, pages)


def _sum(session: Session, user_id: str, *conds) -> int:
    value = session.execute(
        select(func.coalesce(func.sum(AiCreditEntry.delta), 0)).where(
            AiCreditEntry.user_id == user_id, AiCreditEntry.state != "void", *conds
        )
    ).scalar_one()
    return int(value)


def wallet(session: Session, user_id: str, at: datetime | None = None) -> Wallet:
    at = at or datetime.now(UTC)
    plan = has_ai_plan(session, user_id, at)
    spent = -_sum(
        session,
        user_id,
        AiCreditEntry.source == PLAN,
        AiCreditEntry.period_key == period_key(at),
    )
    total = PLAN_MONTHLY if plan else 0
    plan_left = max(0, total - spent)
    extra_left = max(0, _sum(session, user_id, AiCreditEntry.source == EXTRA))
    return Wallet(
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
) -> None:
    """Reserva o máximo que um uso pode custar. Levanta CreditsExhausted."""
    at = at or datetime.now(UTC)
    _lock(session, user_id)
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
