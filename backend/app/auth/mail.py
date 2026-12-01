"""Confirmation and password-reset emails. No FastAPI here (§4.2).

Plain SMTP with STARTTLS, which is what Gmail's app passwords and every
transactional provider speak, so changing provider is a change of four
environment variables and no code. Without SMTP_HOST the code (or link) is
logged: local development needs it, not a mail server.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from urllib.parse import quote

from app.config import get_settings

log = logging.getLogger("app.auth.mail")


_WRAP = (
    "font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;"
    "max-width:480px;margin:0 auto;padding:32px 24px;color:#1d1b18"
)
_BUTTON = (
    "display:inline-block;background:#1d1b18;color:#fff;text-decoration:none;"
    "padding:12px 22px;border-radius:10px;font-size:15px;font-weight:600"
)
_CODE = (
    "display:inline-block;font-family:ui-monospace,Menlo,Consolas,monospace;"
    "font-size:32px;font-weight:600;letter-spacing:8px;padding:14px 20px;"
    "border-radius:12px;background:#eff3fa;color:#0f1c3d"
)
_HTML = (
    f'<div style="{_WRAP}">'
    '<p style="font-size:20px;font-weight:600;margin:0 0 16px">Seu código do Mnemos</p>'
    '<p style="font-size:15px;line-height:1.55;margin:0 0 20px">'
    "Para confirmar seu e-mail e ativar a conta, digite este código no Mnemos:</p>"
    f'<p style="margin:0 0 24px"><span style="{_CODE}">{{code}}</span></p>'
    '<p style="font-size:13px;line-height:1.5;color:#6b665e;margin:0">'
    "O código vale por 30 minutos. Se você não criou esta conta, ignore este e-mail.</p>"
    "</div>"
)


def sender() -> str:
    """The From header: always "Mnemos <address>".

    MAIL_FROM may hold a bare address or a whole "Name <address>"; only the
    address is kept. Wrapping a full "Mnemos <...>" a second time produced
    `Mnemos <Mnemos>, <>`, which Gmail accepted and never delivered.
    """
    settings = get_settings()
    address = parseaddr(settings.mail_from or settings.smtp_user)[1]
    return formataddr(("Mnemos", address))


def _message(to: str, code: str) -> EmailMessage:
    msg = EmailMessage()
    # O código no assunto: dá para ler na notificação, sem abrir o e-mail.
    msg["Subject"] = f"{code} é o seu código do Mnemos"
    msg["From"] = sender()
    msg["To"] = to
    msg.set_content(
        "Olá!\n\n"
        "Para confirmar seu e-mail e ativar a conta, digite este código no Mnemos:\n\n"
        f"    {code}\n\n"
        "O código vale por 30 minutos. Se você não criou esta conta, ignore este e-mail.\n"
    )
    msg.add_alternative(_HTML.format(code=code), subtype="html")
    return msg


def reset_link(token: str) -> str:
    base = get_settings().public_web_url.rstrip("/")
    return f"{base}/redefinir-senha?token={quote(token)}"


_RESET_HTML = (
    f'<div style="{_WRAP}">'
    '<p style="font-size:20px;font-weight:600;margin:0 0 16px">Criar uma senha nova</p>'
    '<p style="font-size:15px;line-height:1.55;margin:0 0 24px">'
    "Recebemos um pedido para trocar a senha da sua conta no Mnemos.</p>"
    f'<p style="margin:0 0 28px"><a href="{{link}}" style="{_BUTTON}">Criar senha nova</a></p>'
    '<p style="font-size:13px;line-height:1.5;color:#6b665e;margin:0">'
    "O link vale por 1 hora e funciona uma vez só. Se não foi você que pediu, "
    "ignore este e-mail: sua senha continua a mesma.</p>"
    "</div>"
)


def _reset_message(to: str, link: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = "Sua senha nova no Mnemos"
    msg["From"] = sender()
    msg["To"] = to
    msg.set_content(
        "Olá!\n\n"
        "Recebemos um pedido para trocar a senha da sua conta no Mnemos.\n"
        "Para criar uma senha nova, abra o link abaixo:\n\n"
        f"{link}\n\n"
        "O link vale por 1 hora e funciona uma vez só. Se não foi você que pediu, "
        "ignore este e-mail: sua senha continua a mesma.\n"
    )
    msg.add_alternative(_RESET_HTML.format(link=link), subtype="html")
    return msg


def send_password_reset(to: str, token: str) -> None:
    """Background task, like the confirmation email."""
    settings = get_settings()
    link = reset_link(token)
    if not settings.smtp_host:
        log.warning("SMTP not configured; password reset link for %s: %s", to, link)
        return
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(_reset_message(to, link))
        log.info("password reset email sent to %s", to)
    except (smtplib.SMTPException, OSError):
        log.exception("could not send the password reset email to %s", to)


def send_verification(to: str, code: str) -> None:
    """Runs after the response (a background task): a slow or failing SMTP
    server must not turn a successful signup into an error. Failures are
    logged; the person can ask for a new code."""
    settings = get_settings()

    if not settings.smtp_host:
        log.warning("SMTP not configured; confirmation code for %s: %s", to, code)
        return

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(_message(to, code))
        log.info("confirmation email sent to %s", to)
    except (smtplib.SMTPException, OSError):
        log.exception("could not send the confirmation email to %s", to)
