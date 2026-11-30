"""/v1/admin — o painel da equipe. Regras de acesso em ``auth.py``.

Fora do OpenAPI público (``include_in_schema=False``): a lista de rotas da API
não conta que o admin existe.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.admin import auth, service
from app.admin.auth import AdminCandidate, CurrentAdmin
from app.admin.schemas import (
    AccountDetail,
    AccountList,
    AdminMe,
    AdminSessionOpened,
    AuditPage,
    CodeBody,
    CouponCreateBody,
    CouponList,
    CouponSummary,
    CouponUpdateBody,
    CreditsBody,
    InviteCreateBody,
    InviteCreated,
    InviteList,
    InvitePeople,
    Ok,
    Overview,
    PaymentsPage,
    TestModeBody,
)
from app.credits import service as credits
from app.deps import DbSession
from app.models import AdminSession, Coupon, Invite, User
from app.payments import coupons
from app.payments import service as payments
from app.payments.products import PRODUCTS

router = APIRouter(prefix="/v1/admin", tags=["admin"], include_in_schema=False)


def _check(session, request: Request, user: User, code: str, now: datetime) -> None:
    try:
        auth.check_code(session, request, user, code, now=now)
    except auth.CodeRejected as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS if exc.locked else status.HTTP_400_BAD_REQUEST,
            "code_locked" if exc.locked else "wrong_code",
        ) from exc


def _account(session, user_id: str) -> User:
    user = session.get(User, user_id)
    if user is None or not user.email:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "account_not_found")
    return user


@router.post("/session", operation_id="adminOpenSession", response_model=AdminSessionOpened)
def open_session(
    body: CodeBody, request: Request, user: AdminCandidate, session: DbSession
) -> AdminSessionOpened:
    now = datetime.now(UTC)
    _check(session, request, user, body.code, now)
    token = auth.open_session(session, user, now=now)
    auth.log(session, request, "login", actor=user, detail="Entrou no admin com o autenticador.")
    session.commit()
    return AdminSessionOpened(token=token, email=user.email or "")


@router.get("/me", operation_id="adminMe", response_model=AdminMe)
def me(admin: CurrentAdmin) -> AdminMe:
    return AdminMe(email=admin.user.email or "")


@router.post("/logout", operation_id="adminLogout", response_model=Ok)
def logout(admin: CurrentAdmin, request: Request, session: DbSession) -> Ok:
    row = session.get(AdminSession, admin.session_id)
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
    auth.log(session, request, "logout", actor=admin.user, detail="Saiu do admin.")
    session.commit()
    return Ok()


@router.get("/overview", operation_id="adminOverview", response_model=Overview)
def overview(
    admin: CurrentAdmin, session: DbSession, days: int = Query(7, ge=1, le=90)
) -> Overview:
    return service.overview(session, days)


@router.get("/accounts", operation_id="adminAccounts", response_model=AccountList)
def accounts(
    admin: CurrentAdmin,
    session: DbSession,
    q: str = Query("", max_length=200),
    filter: Literal["all", "free", "courtesy", "paid", "test"] = "all",
) -> AccountList:
    return service.accounts(session, q, filter)


@router.get("/accounts/{user_id}", operation_id="adminAccount", response_model=AccountDetail)
def account(user_id: str, admin: CurrentAdmin, session: DbSession) -> AccountDetail:
    return service.account_detail(session, _account(session, user_id))


@router.post(
    "/accounts/{user_id}/test-mode", operation_id="adminSetTestMode", response_model=AccountDetail
)
def set_test_mode(
    user_id: str, body: TestModeBody, request: Request, admin: CurrentAdmin, session: DbSession
) -> AccountDetail:
    now = datetime.now(UTC)
    target = _account(session, user_id)
    if body.email.strip().lower() != (target.email or "").lower():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "email_mismatch")
    actor = admin.user
    _check(session, request, actor, body.code, now)
    if target.payments_sandbox != body.enabled:
        target.payments_sandbox = body.enabled
        reason = body.reason.strip()
        auth.log(
            session,
            request,
            "test_on" if body.enabled else "test_off",
            actor=actor,
            target=target,
            detail=(
                f"Marcou como conta de teste. Motivo: {reason}"
                if body.enabled
                else f"Tirou do modo de teste; pagamentos voltam para produção. Motivo: {reason}"
            ),
            now=now,
        )
    session.commit()
    return service.account_detail(session, target, now)


@router.post(
    "/accounts/{user_id}/credits", operation_id="adminAdjustCredits", response_model=AccountDetail
)
def adjust_credits(
    user_id: str, body: CreditsBody, request: Request, admin: CurrentAdmin, session: DbSession
) -> AccountDetail:
    now = datetime.now(UTC)
    target = _account(session, user_id)
    actor = admin.user
    _check(session, request, actor, body.code, now)
    service.adjust_credits(session, target, body.amount, body.reason.strip(), now)
    auth.log(
        session,
        request,
        "credits_adjust",
        actor=actor,
        target=target,
        detail=f"Deu {body.amount} créditos. Motivo: {body.reason.strip()}",
        now=now,
    )
    session.commit()
    return service.account_detail(session, target, now)


@router.get("/payments", operation_id="adminPayments", response_model=PaymentsPage)
def payments_page(
    admin: CurrentAdmin,
    session: DbSession,
    environment: Literal["production", "sandbox"] = payments.PRODUCTION,
    status_filter: Literal["all", "paid", "pending", "expired", "refunded"] = Query(
        "all", alias="status"
    ),
) -> PaymentsPage:
    return service.payments_page(session, environment, status_filter)


@router.get("/invites", operation_id="adminInvites", response_model=InviteList)
def invites(admin: CurrentAdmin, session: DbSession) -> InviteList:
    return InviteList(invites=service.invite_summaries(session, datetime.now(UTC)))


@router.post("/invites", operation_id="adminCreateInvite", response_model=InviteCreated)
def create_invite(
    body: InviteCreateBody, request: Request, admin: CurrentAdmin, session: DbSession
) -> InviteCreated:
    now = datetime.now(UTC)
    actor = admin.user
    _check(session, request, actor, body.code, now)
    invite, code = service.create_invite(session, body.label, body.max_uses, now)
    limit = f", limite de {body.max_uses} contas" if body.max_uses else ""
    auth.log(
        session,
        request,
        "invite_create",
        actor=actor,
        target_label=invite.label,
        detail=f'Criou o convite "{invite.label}"{limit}.',
        now=now,
    )
    session.commit()
    summary = next(i for i in service.invite_summaries(session, now) if i.id == invite.id)
    return InviteCreated(invite=summary, invite_code=code)


@router.post(
    "/invites/{invite_id}/revoke", operation_id="adminRevokeInvite", response_model=InviteList
)
def revoke_invite(
    invite_id: str, body: CodeBody, request: Request, admin: CurrentAdmin, session: DbSession
) -> InviteList:
    now = datetime.now(UTC)
    invite = session.get(Invite, invite_id)
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invite_not_found")
    actor = admin.user
    _check(session, request, actor, body.code, now)
    if invite.revoked_at is None:
        invite.revoked_at = now
        auth.log(
            session,
            request,
            "invite_revoke",
            actor=actor,
            target_label=invite.label,
            detail=f'Revogou o convite "{invite.label}". Quem já entrou continua com a conta.',
            now=now,
        )
    session.commit()
    return InviteList(invites=service.invite_summaries(session, now))


@router.get(
    "/invites/{invite_id}/people", operation_id="adminInvitePeople", response_model=InvitePeople
)
def invite_people(invite_id: str, admin: CurrentAdmin, session: DbSession) -> InvitePeople:
    if invite_id != "none" and session.get(Invite, invite_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invite_not_found")
    return InvitePeople(
        people=service.invite_people(session, "" if invite_id == "none" else invite_id)
    )


@router.get("/audit", operation_id="adminAudit", response_model=AuditPage)
def audit(
    admin: CurrentAdmin,
    session: DbSession,
    type: Literal["all", "test", "invite", "credits", "coupon", "login", "denied"] = "all",
) -> AuditPage:
    return service.audit_page(session, type)


def _coupon_list(session, now: datetime) -> CouponList:
    return CouponList(
        coupons=[
            CouponSummary(
                coupon=c.code,
                description=c.description,
                essencial_cents=(c.prices or {}).get("essencial"),
                ia_cents=(c.prices or {}).get("ia"),
                essencial_list_cents=PRODUCTS["essential"].price_cents,
                ia_list_cents=PRODUCTS["plan"].price_cents,
                redeem_until=c.redeem_until,
                months=c.months,
                max_redemptions=c.max_redemptions,
                used=used,
                featured=c.featured,
                active=c.active,
                expired=now > c.redeem_until,
                created_at=c.created_at,
            )
            for c, used in coupons.all_coupons(session)
        ]
    )


def _brl(cents: int | None) -> str:
    return "—" if cents is None else f"R$ {cents / 100:.2f}".replace(".", ",")


@router.get("/coupons", operation_id="adminCoupons", response_model=CouponList)
def coupon_list(admin: CurrentAdmin, session: DbSession) -> CouponList:
    return _coupon_list(session, datetime.now(UTC))


@router.post("/coupons", operation_id="adminCreateCoupon", response_model=CouponList)
def create_coupon(
    body: CouponCreateBody, request: Request, admin: CurrentAdmin, session: DbSession
) -> CouponList:
    now = datetime.now(UTC)
    actor = admin.user
    _check(session, request, actor, body.code, now)
    until = datetime.combine(body.redeem_until, time(23, 59, 59), tzinfo=credits.TZ)
    try:
        coupon = coupons.create(
            session,
            code=body.coupon,
            description=body.description,
            prices={"essencial": body.essencial_cents, "ia": body.ia_cents},
            redeem_until=until,
            months=body.months,
            max_redemptions=body.max_redemptions,
            featured=body.featured,
            now=now,
        )
    except coupons.CouponError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, exc.reason) from exc
    auth.log(
        session,
        request,
        "coupon_create",
        actor=actor,
        target_label=coupon.code,
        detail=(
            f"Criou o cupom {coupon.code}: Essencial {_brl(body.essencial_cents)}, "
            f"Com IA {_brl(body.ia_cents)}, por {coupon.months} meses, "
            f"até {body.redeem_until.strftime('%d/%m/%Y')}."
        ),
        now=now,
    )
    session.commit()
    return _coupon_list(session, now)


@router.post("/coupons/{coupon_code}", operation_id="adminUpdateCoupon", response_model=CouponList)
def update_coupon(
    coupon_code: str,
    body: CouponUpdateBody,
    request: Request,
    admin: CurrentAdmin,
    session: DbSession,
) -> CouponList:
    now = datetime.now(UTC)
    coupon = session.get(Coupon, coupons.normalize(coupon_code))
    if coupon is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "coupon_not_found")
    actor = admin.user
    _check(session, request, actor, body.code, now)
    changes = []
    if body.active is not None and body.active != coupon.active:
        coupon.active = body.active
        changes.append("ativou" if body.active else "desativou")
    if body.featured is not None and body.featured != coupon.featured:
        if body.featured:
            coupons.unfeature_all(session)
        coupon.featured = body.featured
        changes.append("pôs em destaque no site" if body.featured else "tirou do destaque")
    if changes:
        auth.log(
            session,
            request,
            "coupon_update",
            actor=actor,
            target_label=coupon.code,
            detail=f"{' e '.join(changes).capitalize()} o cupom {coupon.code}.",
            now=now,
        )
    session.commit()
    return _coupon_list(session, now)
