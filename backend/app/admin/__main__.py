"""Admin, pela linha de comando do servidor. É o único jeito de virar admin.

    python -m app.admin autenticador <email> [--arquivo /caminho/uri.txt]
    python -m app.admin remover <email>
    python -m app.admin sessoes
    python -m app.admin encerrar <email>

`autenticador` cria o segredo do aplicativo autenticador da conta (que também
precisa estar em ADMIN_EMAILS no .env). Com --arquivo, o endereço
otpauth:// vai para o arquivo em vez da tela, para virar QR code fora dali.
`encerrar` fecha todas as sessões de admin da conta.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.admin import totp
from app.config import get_settings
from app.db import SessionLocal
from app.models import AdminSession, User


def _user(session, email: str) -> User:
    user = session.execute(
        select(User).where(func.lower(User.email) == email.strip().lower())
    ).scalar_one_or_none()
    if user is None:
        sys.exit(f"Nenhuma conta com o e-mail {email}.")
    return user


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.admin")
    sub = parser.add_subparsers(dest="cmd", required=True)
    enroll = sub.add_parser("autenticador")
    enroll.add_argument("email")
    enroll.add_argument("--arquivo")
    remove = sub.add_parser("remover")
    remove.add_argument("email")
    sub.add_parser("sessoes")
    close = sub.add_parser("encerrar")
    close.add_argument("email")
    args = parser.parse_args(argv)

    with SessionLocal() as session:
        if args.cmd == "autenticador":
            user = _user(session, args.email)
            if (user.email or "").lower() not in get_settings().admin_email_list:
                print("Atenção: este e-mail não está em ADMIN_EMAILS; o admin continua fechado.")
            secret = totp.new_secret()
            user.admin_totp_secret = secret
            user.admin_totp_last = None
            now = datetime.now(UTC)
            for row in session.execute(
                select(AdminSession).where(
                    AdminSession.user_id == user.id, AdminSession.revoked_at.is_(None)
                )
            ).scalars():
                row.revoked_at = now
            session.commit()
            link = totp.uri(secret, user.email or "")
            if args.arquivo:
                fd = os.open(args.arquivo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(link + "\n")
                print(f"Autenticador criado para {user.email}. Endereço salvo em {args.arquivo}.")
            else:
                print(f"Autenticador criado para {user.email}:")
                print(link)
            print("Sessões de admin anteriores desta conta foram encerradas.")
        elif args.cmd == "remover":
            user = _user(session, args.email)
            user.admin_totp_secret = None
            user.admin_totp_last = None
            session.commit()
            print(f"Autenticador removido de {user.email}. O admin fica fechado para ela.")
        elif args.cmd == "sessoes":
            rows = session.execute(
                select(AdminSession, User.email)
                .join(User, User.id == AdminSession.user_id)
                .where(AdminSession.revoked_at.is_(None))
                .order_by(AdminSession.last_seen_at.desc())
            ).all()
            if not rows:
                print("Nenhuma sessão de admin aberta.")
            for row, email in rows:
                print(
                    f"{email}  aberta {row.created_at:%d/%m %H:%M}"
                    f"  último uso {row.last_seen_at:%d/%m %H:%M}"
                )
        elif args.cmd == "encerrar":
            user = _user(session, args.email)
            now = datetime.now(UTC)
            n = 0
            for row in session.execute(
                select(AdminSession).where(
                    AdminSession.user_id == user.id, AdminSession.revoked_at.is_(None)
                )
            ).scalars():
                row.revoked_at = now
                n += 1
            session.commit()
            print(f"{n} sessão(ões) de admin encerrada(s) para {user.email}.")


if __name__ == "__main__":
    main()
