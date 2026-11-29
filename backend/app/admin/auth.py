"""Quem entra no admin, e como.

Três travas, todas no servidor:

1. O e-mail da conta está em ``ADMIN_EMAILS`` (o .env do servidor) **e** a
   conta tem um autenticador cadastrado pela linha de comando do servidor.
   Não existe tela nem API que torne alguém admin.
2. Entrar pede o código do autenticador e abre uma sessão de admin própria,
   separada do login normal (header ``X-Admin-Session``).
3. Ações que mudam algo pedem o código de novo.

Para todo o resto do mundo, qualquer rota ``/v1/admin`` responde 404, como se
não existisse, e a tentativa de quem estava logado vai para o registro.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin import totp
from app.auth.service import AuthError, verify_access_token
from app.config import get_settings
from app.db import get_session
from app.models import AdminEvent, AdminSession, User

SESSION_IDLE = timedelta(days=30)
LOCK_AFTER = 5
LOCK_WINDOW = timedelta(minutes=10)
DENIED_LOG_EVERY = timedelta(minutes=10)


class CodeRejected(Exception):
    def __init__(self, locked: bool = False) -> None:
        super().__init__("locked" if locked else "wrong code")
        self.locked = locked


@dataclass
class Admin:
    user: User
    session_id: str


def is_admin(user: User | None) -> bool:
    if user is None or not user.email or not user.admin_totp_secret:
        return False
    return user.email.lower() in get_settings().admin_email_list


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request | None) -> str:
    if request is None:
        return ""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


def log(
    session: Session,
    request: Request | None,
    action: str,
    *,
    actor: User | None,
    target: User | None = None,
    target_label: str = "",
    detail: str = "",
    now: datetime | None = None,
) -> None:
    session.add(
        AdminEvent(
            id=secrets.token_hex(18),
            at=now or datetime.now(UTC),
            action=action,
            actor_id=actor.id if actor else None,
            actor_label=(actor.email if actor and actor.email else "conta sem e-mail")[:320],
            target_id=target.id if target else None,
            target_label=(target.email if target and target.email else target_label)[:320],
            detail=detail,
            ip=client_ip(request),
            user_agent=(request.headers.get("user-agent", "") if request else "")[:200],
        )
    )
    session.flush()


def check_code(
    session: Session, request: Request | None, user: User, code: str, *, now: datetime
) -> None:
    """Confere o código do autenticador. Cinco erros em 10 minutos travam por
    10 minutos; cada erro vai para o registro."""
    recent = session.execute(
        select(func.count(AdminEvent.id)).where(
            AdminEvent.actor_id == user.id,
            AdminEvent.action == "code_failed",
            AdminEvent.at > now - LOCK_WINDOW,
        )
    ).scalar_one()
    if recent >= LOCK_AFTER:
        raise CodeRejected(locked=True)
    counter = totp.match(user.admin_totp_secret or "", code, now.timestamp())
    # Um código mais velho que o último aceito não vale de novo.
    if counter is None or counter < (user.admin_totp_last or 0):
        log(session, request, "code_failed", actor=user, detail="Código do autenticador errado.")
        session.commit()
        raise CodeRejected(locked=recent + 1 >= LOCK_AFTER)
    user.admin_totp_last = counter
    session.flush()


def open_session(session: Session, user: User, *, now: datetime) -> str:
    token = secrets.token_urlsafe(32)
    session.add(
        AdminSession(
            id=secrets.token_hex(18),
            token_hash=_hash(token),
            user_id=user.id,
            created_at=now,
            last_seen_at=now,
        )
    )
    session.flush()
    return token


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


def _member(session: Session, authorization: str | None) -> User | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        user_id, _ = verify_access_token(authorization.split(" ", 1)[1].strip())
    except AuthError:
        return None
    return session.get(User, user_id)


def _denied(session: Session, request: Request, user: User, now: datetime) -> None:
    """Registra quem tentou (uma linha a cada 10 minutos por conta, para um
    script insistente não encher o registro)."""
    last = session.execute(
        select(func.max(AdminEvent.at)).where(
            AdminEvent.actor_id == user.id, AdminEvent.action == "denied"
        )
    ).scalar_one()
    if last is None or last < now - DENIED_LOG_EVERY:
        log(
            session,
            request,
            "denied",
            actor=user,
            detail=f"Tentou {request.method} {request.url.path}. Recebeu 404.",
            now=now,
        )
        session.commit()


def admin_candidate(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """A conta logada, se ela pode ser admin. Para entrar (antes da sessão)."""
    now = datetime.now(UTC)
    user = _member(session, authorization)
    if user is None:
        raise _not_found()
    if not is_admin(user):
        _denied(session, request, user, now)
        raise _not_found()
    return user


def current_admin(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(admin_candidate)],
    x_admin_session: Annotated[str | None, Header()] = None,
) -> Admin:
    """Um admin com sessão de admin aberta."""
    now = datetime.now(UTC)
    row = (
        session.execute(
            select(AdminSession).where(AdminSession.token_hash == _hash(x_admin_session))
        ).scalar_one_or_none()
        if x_admin_session
        else None
    )
    if (
        row is None
        or row.user_id != user.id
        or row.revoked_at is not None
        or row.last_seen_at < now - SESSION_IDLE
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "admin_session_required")
    if row.last_seen_at < now - timedelta(minutes=5):
        row.last_seen_at = now
        session.commit()
    return Admin(user=user, session_id=row.id)


CurrentAdmin = Annotated[Admin, Depends(current_admin)]
AdminCandidate = Annotated[User, Depends(admin_candidate)]
