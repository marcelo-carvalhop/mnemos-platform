"""Códigos de autenticador (TOTP, RFC 6238), os de 6 dígitos que mudam a
cada 30 segundos no Google Authenticator, 1Password e afins.

Implementado aqui, em poucas linhas, para não trazer uma dependência só para
isso: HMAC-SHA1 sobre o contador de 30 em 30 segundos.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

STEP = 30
DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**DIGITS
    return f"{value:0{DIGITS}d}"


def match(secret: str, code: str, at: float) -> int | None:
    """O contador do código, se ele vale agora (aceita 30 s para cada lado,
    para relógios um pouco fora). None se não vale."""
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != DIGITS:
        return None
    counter = int(at // STEP)
    for delta in (0, -1, 1):
        if hmac.compare_digest(code_at(secret, counter + delta), code):
            return counter + delta
    return None


def uri(secret: str, email: str) -> str:
    label = quote(f"Mnemos Admin:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer=Mnemos%20Admin&digits=6&period=30"
