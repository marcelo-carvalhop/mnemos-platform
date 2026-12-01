"""Authentication (§8.1, §8.2). No FastAPI here (§4.2).

The shape follows one decision that removes most of the usual complexity:
**the anonymous period creates a real user row with no credentials.** §8.1 says
account creation comes after the first generation, and the naive reading is
that anonymous data lives somewhere else and is migrated later. It does not
have to. Every row already carries `user_id` (§5.5), so if the anonymous
device owns a real user from first launch, "signup" is that user gaining an
email and a password — zero rows move, and there is no migration to get wrong.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Device, Invite, RefreshToken, User
from app.quota import service as quota

# §8.2 — "long-lived enough that a week in the subway changes nothing".
# The whole app works offline; expiring the session because sync could not
# reach the server is the worst possible bug in an offline-first product.
ACCESS_TOKEN_TTL = timedelta(days=30)
REFRESH_TOKEN_TTL = timedelta(days=365)

_ALGORITHM = "HS256"
_PBKDF2_ROUNDS = 600_000


class AuthError(Exception):
    """Credentials rejected."""


class TokenReuseDetected(AuthError):
    """A rotated refresh token was presented again (§8.2).

    Either the token leaked or a client is retrying blindly. Both are handled
    the same way: every token in that family is revoked, because we cannot tell
    the attacker from the legitimate holder.
    """


class InviteInvalid(AuthError):
    """Invite-only mode, and the code given is not the one configured."""


class EmailNotVerified(AuthError):
    """The password is right but the address never answered the link."""


class CodeRefused(AuthError):
    """The confirmation code did not open the account. `reason` is what the
    client shows: `code_invalid`, `code_expired` or `code_attempts`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AccountRequired(AuthError):
    """Invite-only mode refuses anonymous accounts: only someone who signed up
    with the invite code and an email address gets in."""


class AttestationRequired(AuthError):
    """§8.1 — with one free generation per lifetime, a reinstall doubles the
    entire free allocation. The device token is the only thing in the way, so
    attestation is what makes that identity survive a reinstall."""


# The confirmation code is typed in the same sitting: half an hour is plenty,
# and short enough that a leaked email is soon worthless.
VERIFICATION_TTL = timedelta(minutes=30)
# Wrong codes allowed against one code before it dies (one in a million each).
MAX_CODE_ATTEMPTS = 5
# Asking for a code again sooner than this sends nothing: a button pressed
# five times should not be five emails.
RESEND_INTERVAL = timedelta(seconds=60)
# A reset link is a key to the account: short-lived, single use.
PASSWORD_RESET_TTL = timedelta(hours=1)


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    user_id: str
    expires_in: int


def _secret() -> str:
    settings = get_settings()
    secret = settings.jwt_secret
    if not secret:
        raise RuntimeError("JWT_SECRET is not configured")
    return secret


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """PBKDF2-SHA256. Stdlib, so no extra dependency for one call site."""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        _, rounds, salt_hex, digest_hex = encoded.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(rounds)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def _hash_token(token: str) -> str:
    """Refresh tokens are stored hashed (§8.2).

    Plain SHA-256 rather than a password hash: these are 256 bits of CSPRNG
    output, so there is no dictionary to defend against and the cost of a slow
    hash would buy nothing.
    """
    return hashlib.sha256(token.encode()).hexdigest()


def _issue_access_token(user_id: str, device_id: str, now: datetime) -> str:
    payload = {
        "sub": user_id,
        "did": device_id,
        "iat": int(now.timestamp()),
        "exp": int((now + ACCESS_TOKEN_TTL).timestamp()),
    }
    return jwt.encode(payload, _secret(), algorithm=_ALGORITHM)


def verify_access_token(token: str) -> tuple[str, str]:
    """Returns `(user_id, device_id)` or raises."""
    try:
        payload = jwt.decode(token, _secret(), algorithms=[_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("access token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError("invalid access token") from exc
    return payload["sub"], payload["did"]


def _issue_pair(
    session: Session,
    user_id: str,
    device_id: str,
    now: datetime,
    *,
    family_id: str | None = None,
) -> TokenPair:
    raw_refresh = secrets.token_urlsafe(32)
    session.add(
        RefreshToken(
            id=secrets.token_hex(16),
            user_id=user_id,
            device_id=device_id,
            family_id=family_id or secrets.token_hex(16),
            token_hash=_hash_token(raw_refresh),
            issued_at=now,
            expires_at=now + REFRESH_TOKEN_TTL,
            used_at=None,
            revoked=False,
        )
    )
    session.flush()
    return TokenPair(
        access_token=_issue_access_token(user_id, device_id, now),
        refresh_token=raw_refresh,
        user_id=user_id,
        expires_in=int(ACCESS_TOKEN_TTL.total_seconds()),
    )


def register_device(
    session: Session,
    *,
    device_id: str,
    platform: str,
    attested: bool,
    now: datetime | None = None,
    require_attestation: bool = True,
) -> TokenPair:
    """First launch: a real user with no credentials, plus the device (§8.1)."""
    now = now or datetime.now(UTC)

    if get_settings().invite_only:
        raise AccountRequired("this server only admits invited accounts")

    if require_attestation and not attested:
        raise AttestationRequired(
            "device attestation is required before an anonymous quota is granted"
        )

    existing = session.get(Device, device_id)
    if existing is not None and existing.user_id is not None:
        # Re-registering the same device returns to the same account rather
        # than minting a second free allowance.
        return _issue_pair(session, existing.user_id, device_id, now)

    if existing is None:
        # A first launch can register twice at once (the app's bootstrap and a
        # resume racing). Both requests see no device; the second insert then
        # hits the primary key. That loser must land on the winner's account —
        # exactly what a sequential retry gets above — not answer 500, and not
        # leave behind the orphan user it created.
        try:
            with session.begin_nested():
                user = User(id=secrets.token_hex(18), email=None)
                session.add(user)
                session.flush()
                session.add(
                    Device(id=device_id, user_id=user.id, platform=platform, attested=attested)
                )
                session.flush()
        except IntegrityError:
            winner = session.execute(select(Device).where(Device.id == device_id)).scalar_one()
            return _issue_pair(session, winner.user_id, device_id, now)
        return _issue_pair(session, user.id, device_id, now)

    user = User(id=secrets.token_hex(18), email=None)
    session.add(user)
    session.flush()
    existing.user_id = user.id
    existing.attested = attested
    session.flush()

    # §8.4 against §8.1. A device whose free generation was already spent
    # carries that across account deletion, so deleting and registering again
    # does not mint a second one — the same attack a reinstall is, with an
    # extra step. The new account starts with its lifetime allowance used.
    if existing is not None and existing.free_grant_spent:
        quota.mark_lifetime_spent(session, user.id)

    return _issue_pair(session, user.id, device_id, now)


def attach_credentials(
    session: Session,
    *,
    user_id: str,
    email: str,
    password: str,
    device_id: str,
    now: datetime | None = None,
) -> TokenPair:
    """Signup for a device that already has an anonymous account (§8.1).

    Nothing moves: the rows already belong to this `user_id`. The account
    simply gains a way to sign in from somewhere else.
    """
    now = now or datetime.now(UTC)
    email = email.strip().lower()

    taken = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if taken is not None:
        raise AuthError("email already registered")

    user = session.get(User, user_id)
    if user is None:
        raise AuthError("unknown user")
    if user.email is not None:
        raise AuthError("this account already has credentials")

    user.email = email
    user.password_hash = hash_password(password)
    session.flush()

    return _issue_pair(session, user.id, device_id, now)


def login(
    session: Session,
    *,
    email: str,
    password: str,
    device_id: str,
    now: datetime | None = None,
) -> TokenPair:
    now = now or datetime.now(UTC)
    user = session.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()

    # Same error and comparable work whether the address exists or not, so the
    # endpoint does not answer "is this email registered?".
    if user is None or user.password_hash is None:
        hash_password(password)
        raise AuthError("invalid credentials")
    if not verify_password(password, user.password_hash):
        raise AuthError("invalid credentials")
    # After the password, never before: refusing an unconfirmed address
    # earlier would tell anyone which addresses are registered.
    if get_settings().require_email_verification and user.email_verified_at is None:
        raise EmailNotVerified("email not confirmed")

    return _issue_pair(session, user.id, device_id, now)


class GoogleTokenInvalid(AuthError):
    """O token do Google não confere (assinatura, emissor, público, validade)
    ou o e-mail dele não foi confirmado pelo Google."""


def verify_google(credential: str) -> dict:
    """Confere o ID token do botão do Google e devolve os dados dele."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    client_id = get_settings().google_client_id
    if not client_id:
        raise GoogleTokenInvalid("google sign-in is not configured")
    try:
        info = id_token.verify_oauth2_token(credential, google_requests.Request(), client_id)
    except ValueError as exc:
        raise GoogleTokenInvalid(str(exc)) from exc
    if not info.get("email") or not info.get("email_verified"):
        raise GoogleTokenInvalid("google account without a verified email")
    return info


@dataclass(frozen=True)
class GoogleSignIn:
    pair: TokenPair
    created: bool


def google_sign_in(
    session: Session,
    *,
    credential: str,
    device_id: str,
    invite_code: str | None,
    now: datetime | None = None,
) -> GoogleSignIn:
    """Entrar ou criar conta com o Google.

    O Google já confirmou o e-mail, então uma conta com o mesmo e-mail é a
    mesma pessoa: ela é ligada a esta conta Google e entra. Sem conta, nasce
    uma nova (plano grátis), com as mesmas regras de convite do cadastro.
    """
    now = now or datetime.now(UTC)
    info = verify_google(credential)
    sub = str(info["sub"])
    email = str(info["email"]).strip().lower()

    user = session.execute(select(User).where(User.google_sub == sub)).scalar_one_or_none()
    if user is None:
        user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is not None and user.google_sub and user.google_sub != sub:
            raise GoogleTokenInvalid("email already linked to another google account")
    if user is not None:
        user.google_sub = sub
        if user.email_verified_at is None:
            user.email_verified_at = now
            user.email_verification_hash = None
        session.flush()
        return GoogleSignIn(pair=_issue_pair(session, user.id, device_id, now), created=False)

    settings = get_settings()
    invite = find_invite(session, invite_code, now=now)
    if invite is None and (settings.invite_required or normalise_invite(invite_code or "")):
        raise InviteInvalid("invalid invite code")
    user = User(
        id=secrets.token_hex(18),
        email=email,
        password_hash=None,
        email_verified_at=now,
        invite_id=invite.id if invite is not None else None,
        google_sub=sub,
    )
    session.add(user)
    session.flush()
    return GoogleSignIn(pair=_issue_pair(session, user.id, device_id, now), created=True)


@dataclass(frozen=True)
class Registration:
    """What `register` produced: a session when no confirmation is needed, or
    the raw link token to email when it is. Never both."""

    email: str
    pair: TokenPair | None
    verification_code: str | None


def invite_codes() -> list[str]:
    """INVITE_CODE may list several codes separated by commas, so a new one can
    go out without taking back the ones already handed out."""
    raw = get_settings().invite_code
    return [code.strip().lower() for code in raw.split(",") if code.strip()]


def normalise_invite(code: str) -> str:
    return code.strip().lower()


def invite_hash(code: str) -> str:
    return hashlib.sha256(normalise_invite(code).encode()).hexdigest()


def invite_hint(code: str) -> str:
    return normalise_invite(code)[:4]


def find_invite(session: Session, given: str | None, *, now: datetime) -> Invite | None:
    """The invite a code opens, or None when it opens nothing.

    A code from INVITE_CODE that is not in the table yet becomes a row here,
    named after its position in the list, so the people it brings in are
    counted like everyone else's. A revoked code, or one that reached its
    limit, opens nothing.
    """
    code = normalise_invite(given or "")
    if not code:
        return None

    invite = session.execute(
        select(Invite).where(Invite.code_hash == invite_hash(code))
    ).scalar_one_or_none()

    if invite is None:
        listed = invite_codes()
        # Every listed code is compared, match or not, so the time taken says
        # nothing about which one came close.
        position = 0
        for index, candidate in enumerate(listed, start=1):
            if hmac.compare_digest(code.encode(), candidate.encode()):
                position = index
        if not position:
            return None
        invite = Invite(
            id=secrets.token_hex(18),
            code_hash=invite_hash(code),
            code_hint=invite_hint(code),
            label=f"INVITE_CODE nº {position}",
            created_at=now,
        )
        try:
            with session.begin_nested():
                session.add(invite)
                session.flush()
        except IntegrityError:
            # Two signups with the same new code at once: the other made it.
            invite = session.execute(
                select(Invite).where(Invite.code_hash == invite_hash(code))
            ).scalar_one()

    if invite.revoked_at is not None:
        return None
    if invite.max_uses is not None:
        used = session.execute(
            select(func.count()).select_from(User).where(User.invite_id == invite.id)
        ).scalar_one()
        if used >= invite.max_uses:
            return None
    return invite


def _code_hash(user_id: str, code: str) -> str:
    # Salted with the account: the same six digits on two accounts do not
    # share a hash.
    return _hash_token(f"{user_id}:{code}")


def _new_verification(user: User, now: datetime) -> str:
    """A fresh 6-digit code for the address. Replaces any earlier one."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    user.email_verification_hash = _code_hash(user.id, code)
    user.email_verification_sent_at = now
    user.email_verification_attempts = 0
    return code


def register(
    session: Session,
    *,
    email: str,
    password: str,
    device_id: str,
    invite_code: str | None,
    now: datetime | None = None,
) -> Registration:
    """A new account with credentials from the start.

    The anonymous-first path (§8.1) stays for open servers; an invite-only
    server admits nobody without the code and an address, so the account is
    born with both. No device row: login never needed one, and the free
    allowance that devices guard is a per-account grant here, behind the
    invite.
    """
    now = now or datetime.now(UTC)
    settings = get_settings()
    email = email.strip().lower()

    # The invite first: without it, the endpoint answers nothing about which
    # addresses exist. On an open server a code is optional, and still
    # recorded when it is a real one.
    invite = find_invite(session, invite_code, now=now)
    # Com cadastro aberto o convite é opcional, mas um código digitado errado
    # ainda é avisado: a pessoa achava que tinha um.
    if invite is None and (settings.invite_required or normalise_invite(invite_code or "")):
        raise InviteInvalid("invalid invite code")
    invite_id = invite.id if invite is not None else None

    user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is not None:
        if not settings.require_email_verification or user.email_verified_at is not None:
            raise AuthError("email already registered")
        # Signed up before and never confirmed — typically a lost email or a
        # mistyped password. Take the new password and send a fresh code; the
        # old code stops working, so only the latest attempt can be confirmed.
        user.password_hash = hash_password(password)
        user.invite_id = invite_id or user.invite_id
        token = _new_verification(user, now)
        session.flush()
        return Registration(email=email, pair=None, verification_code=token)

    user = User(
        id=secrets.token_hex(18),
        email=email,
        password_hash=hash_password(password),
        email_verified_at=None if settings.require_email_verification else now,
        email_verification_attempts=0,
        invite_id=invite_id,
    )
    session.add(user)
    token = _new_verification(user, now) if settings.require_email_verification else None
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as exc:
        # The same address registering twice at once.
        raise AuthError("email already registered") from exc

    if token is not None:
        return Registration(email=email, pair=None, verification_code=token)
    return Registration(
        email=email, pair=_issue_pair(session, user.id, device_id, now), verification_code=None
    )


def verify_code(
    session: Session,
    *,
    email: str,
    code: str,
    device_id: str,
    now: datetime | None = None,
) -> tuple[str, TokenPair]:
    """Confirms the address with the emailed code and signs this client in:
    the code is proof of the inbox, which is what a password reset trusts too.

    Raises CodeRefused. A wrong code counts as an attempt (the caller commits
    before answering, so the count sticks); after MAX_CODE_ATTEMPTS the code
    dies and only a new one works. An unknown or already confirmed address
    answers like a wrong code, so this does not reveal who is pending."""
    now = now or datetime.now(UTC)
    digits = "".join(ch for ch in code if ch.isdigit())
    user = session.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()
    if user is None or user.email_verified_at is not None or not user.email_verification_hash:
        raise CodeRefused("code_invalid")
    if user.email_verification_attempts >= MAX_CODE_ATTEMPTS:
        raise CodeRefused("code_attempts")
    sent = user.email_verification_sent_at
    if sent is None or sent + VERIFICATION_TTL <= now:
        raise CodeRefused("code_expired")
    if len(digits) != 6 or not hmac.compare_digest(
        _code_hash(user.id, digits), user.email_verification_hash
    ):
        user.email_verification_attempts += 1
        session.flush()
        if user.email_verification_attempts >= MAX_CODE_ATTEMPTS:
            raise CodeRefused("code_attempts")
        raise CodeRefused("code_invalid")

    user.email_verified_at = now
    user.email_verification_hash = None
    user.email_verification_attempts = 0
    session.flush()
    return user.email, _issue_pair(session, user.id, device_id, now)


def request_password_reset(
    session: Session, *, email: str, now: datetime | None = None
) -> str | None:
    """A reset token for a registered address, or None.

    The caller answers the same either way, so the form does not reveal who
    has an account. A request within a minute of the previous one is ignored
    (a double tap, or someone filling another person's inbox).
    """
    now = now or datetime.now(UTC)
    user = session.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()
    if user is None or user.email is None:
        return None
    sent = user.password_reset_sent_at
    if sent is not None and now - sent < RESEND_INTERVAL:
        return None
    token = secrets.token_urlsafe(32)
    user.password_reset_hash = _hash_token(token)
    user.password_reset_sent_at = now
    session.flush()
    return token


def reset_password(
    session: Session,
    *,
    token: str,
    password: str,
    device_id: str,
    now: datetime | None = None,
) -> TokenPair:
    """Sets the new password and signs this device in.

    Every other session of the account ends: whoever asked for the reset may
    be doing it because someone else got in. The link also proves the inbox,
    so an unconfirmed address counts as confirmed from here on.
    """
    now = now or datetime.now(UTC)
    user = session.execute(
        select(User).where(User.password_reset_hash == _hash_token(token))
    ).scalar_one_or_none()
    if user is None or user.email is None:
        raise AuthError("invalid or already used link")
    sent = user.password_reset_sent_at
    if sent is None or sent + PASSWORD_RESET_TTL <= now:
        raise AuthError("link expired")

    user.password_hash = hash_password(password)
    user.password_reset_hash = None
    user.password_reset_sent_at = None
    if user.email_verified_at is None:
        user.email_verified_at = now
    session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False))
        .values(revoked=True)
    )
    session.flush()
    return _issue_pair(session, user.id, device_id, now)


def resend_verification(session: Session, *, email: str, now: datetime | None = None) -> str | None:
    """A fresh code for an unconfirmed address, or None. The caller answers
    the same either way, so this does not reveal who is registered."""
    now = now or datetime.now(UTC)
    user = session.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()
    if user is None or user.email_verified_at is not None:
        return None
    sent = user.email_verification_sent_at
    if sent is not None and now - sent < RESEND_INTERVAL:
        return None
    token = _new_verification(user, now)
    session.flush()
    return token


def require_member(session: Session, user_id: str) -> None:
    """Invite-only mode: an account must have an email, confirmed when
    confirmation is on. Anonymous accounts from before the switch stop here."""
    settings = get_settings()
    if not settings.invite_only:
        return
    user = session.get(User, user_id)
    if user is None or user.email is None:
        raise AccountRequired("an invited account is required")
    if settings.require_email_verification and user.email_verified_at is None:
        raise AccountRequired("an invited account is required")


def refresh(
    session: Session,
    *,
    refresh_token: str,
    now: datetime | None = None,
) -> TokenPair:
    """Rotates the refresh token, detecting reuse (§8.2)."""
    now = now or datetime.now(UTC)
    token_hash = _hash_token(refresh_token)

    record = session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    ).scalar_one_or_none()

    if record is None:
        raise AuthError("unknown refresh token")

    if record.used_at is not None or record.revoked:
        # Already rotated. Either it leaked or a client replayed it; we cannot
        # tell, so the whole family goes.
        session.execute(
            RefreshToken.__table__.update()
            .where(RefreshToken.family_id == record.family_id)
            .values(revoked=True)
        )
        session.flush()
        raise TokenReuseDetected("refresh token reuse detected; family revoked")

    if record.expires_at <= now:
        raise AuthError("refresh token expired")

    record.used_at = now
    session.flush()

    return _issue_pair(session, record.user_id, record.device_id, now, family_id=record.family_id)
