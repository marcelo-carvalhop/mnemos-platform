"""Os números e as listas do admin.

Contas de teste (``users.payments_sandbox``) ficam fora de tudo o que mede o
produto — contas, uso, créditos, receita —, para o número que aparece aqui ser
o de gente de verdade. Elas continuam visíveis nas listas, marcadas.
"""

from __future__ import annotations

import secrets
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.admin.schemas import (
    AccountDetail,
    AccountList,
    AccountRow,
    AuditLine,
    AuditPage,
    CreditLine,
    DayCount,
    InvitePerson,
    InviteSummary,
    Kpi,
    MixLine,
    Overview,
    PaymentLine,
    PaymentsPage,
    SpendLine,
    Subscription,
)
from app.auth.service import invite_hash, invite_hint
from app.credits import service as credits
from app.models import (
    AdminEvent,
    AiCreditEntry,
    Card,
    Deck,
    Device,
    GenerationJob,
    Invite,
    PaymentCheckout,
    PaymentEvent,
    Review,
    TerminalCredential,
    User,
)
from app.payments import service as payments
from app.payments.products import PRODUCTS, SUBSCRIPTIONS

TZ = credits.TZ
TZ_NAME = "America/Sao_Paulo"

# Os filtros do registro: cada um junta as ações de um assunto.
AUDIT_GROUPS = {
    "test": ("test_on", "test_off"),
    "invite": ("invite_create", "invite_revoke"),
    "credits": ("credits_adjust",),
    "coupon": ("coupon_create", "coupon_update"),
    "login": ("login", "logout"),
    "denied": ("denied", "code_failed"),
}
METHODS = {"PIX": "Pix", "CREDIT_CARD": "Cartão", "BOLETO": "Boleto"}


def _test_ids():
    return select(User.id).where(User.payments_sandbox.is_(True))


def _today(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(TZ).date(), time(0), TZ)


def _month(now: datetime) -> datetime:
    local = now.astimezone(TZ)
    return datetime(local.year, local.month, 1, tzinfo=TZ)


def _count(session: Session, *conds, column=User.id) -> int:
    return int(session.execute(select(func.count(column)).where(*conds)).scalar_one())


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def audit_line(ev: AdminEvent) -> AuditLine:
    return AuditLine(
        at=ev.at,
        action=ev.action,
        actor=ev.actor_label,
        target=ev.target_label,
        detail=ev.detail,
        ip=ev.ip,
        user_agent=ev.user_agent,
    )


def payment_line(row: PaymentCheckout, email: str) -> PaymentLine:
    product = PRODUCTS.get(row.product)
    label = product.label if product else row.product
    if row.product in SUBSCRIPTIONS and row.provider_checkout_id is None:
        label = f"{label} · renovação"
    return PaymentLine(
        id=row.id,
        at=row.created_at,
        user_id=row.user_id,
        email=email,
        product=row.product,
        label=label,
        method=METHODS.get(row.billing_type or "", row.billing_type),
        status=row.status,
        environment=row.environment,
        value_cents=row.value_cents,
        net_cents=row.net_cents,
        credits=row.credits,
        paid_at=row.paid_at,
        refunded_at=row.refunded_at,
        provider_ref=row.provider_payment_id or row.provider_checkout_id,
    )


def _paid(user: User, now: datetime) -> bool:
    return any(u and u > now for u in (user.ai_plan_until, user.essential_until))


def _plan_label(user: User, now: datetime) -> str:
    if user.ai_plan_until and user.ai_plan_until > now:
        return "Com IA"
    if user.complimentary_until and user.complimentary_until > now:
        return "Cortesia (Com IA)"
    if user.essential_until and user.essential_until > now:
        return "Essencial"
    return "Grátis"


def _payments_with_email(session: Session, *conds, limit: int = 100) -> list[PaymentLine]:
    rows = session.execute(
        select(PaymentCheckout, User.email)
        .join(User, User.id == PaymentCheckout.user_id)
        .where(*conds)
        .order_by(PaymentCheckout.created_at.desc())
        .limit(limit)
    ).all()
    return [payment_line(row, email or "") for row, email in rows]


# ---------------------------------------------------------------- visão geral


def invite_summaries(session: Session, now: datetime) -> list[InviteSummary]:
    month = _month(now)
    week = now - timedelta(days=7)
    people = dict(
        session.execute(
            select(User.invite_id, func.count(User.id))
            .where(User.email.is_not(None))
            .group_by(User.invite_id)
        ).all()
    )
    active = dict(
        session.execute(
            select(User.invite_id, func.count(func.distinct(Review.user_id)))
            .join(User, User.id == Review.user_id)
            .where(Review.reviewed_at >= week)
            .group_by(User.invite_id)
        ).all()
    )
    paying = dict(
        session.execute(
            select(User.invite_id, func.count(User.id))
            .where(
                or_(User.ai_plan_until > now, User.essential_until > now),
                User.payments_sandbox.is_(False),
            )
            .group_by(User.invite_id)
        ).all()
    )
    spent = dict(
        session.execute(
            select(User.invite_id, -func.sum(AiCreditEntry.delta))
            .join(User, User.id == AiCreditEntry.user_id)
            .where(
                AiCreditEntry.delta < 0,
                AiCreditEntry.state == "final",
                AiCreditEntry.kind.in_(("generation", "chat")),
                AiCreditEntry.created_at >= month,
            )
            .group_by(User.invite_id)
        ).all()
    )
    out = [
        InviteSummary(
            id=inv.id,
            label=inv.label,
            hint=inv.code_hint.upper(),
            people=int(people.get(inv.id, 0)),
            active=int(active.get(inv.id, 0)),
            paying=int(paying.get(inv.id, 0)),
            credits=int(spent.get(inv.id, 0) or 0),
            max_uses=inv.max_uses,
            created_at=inv.created_at,
            revoked=inv.revoked_at is not None,
        )
        for inv in session.execute(select(Invite).order_by(Invite.created_at.desc())).scalars()
    ]
    if people.get(None):
        out.append(
            InviteSummary(
                id="",
                label="Sem convite",
                hint="",
                people=int(people.get(None, 0)),
                active=int(active.get(None, 0)),
                paying=int(paying.get(None, 0)),
                credits=int(spent.get(None, 0) or 0),
                max_uses=None,
                created_at=None,
                revoked=False,
            )
        )
    return out


def overview(session: Session, days: int, now: datetime | None = None) -> Overview:
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)
    month = _month(now)
    tests = _test_ids()
    real = (User.email.is_not(None), User.payments_sandbox.is_(False))

    accounts = _count(session, *real)
    new = _count(session, *real, User.created_at >= since)
    active = int(
        session.execute(
            select(func.count(func.distinct(Review.user_id))).where(
                Review.reviewed_at >= since, Review.user_id.not_in(tests)
            )
        ).scalar_one()
    )
    reviews_today = _count(
        session,
        Review.reviewed_at >= _today(now),
        Review.user_id.not_in(tests),
        column=Review.id,
    )
    by_kind = dict(
        session.execute(
            select(AiCreditEntry.kind, -func.sum(AiCreditEntry.delta))
            .where(
                AiCreditEntry.delta < 0,
                AiCreditEntry.state == "final",
                AiCreditEntry.kind.in_(("generation", "chat")),
                AiCreditEntry.created_at >= month,
                AiCreditEntry.user_id.not_in(tests),
            )
            .group_by(AiCreditEntry.kind)
        ).all()
    )
    generation = int(by_kind.get("generation") or 0)
    chat = int(by_kind.get("chat") or 0)
    month_jobs = (
        GenerationJob.finished_at >= month,
        GenerationJob.user_id.not_in(tests),
    )
    pages = int(
        session.execute(
            select(
                func.coalesce(
                    func.sum(GenerationJob.pages_read * credits.CREDITS_PER_PAGE),
                    0,
                )
            ).where(*month_jobs, GenerationJob.status == "ready", GenerationJob.pages_read > 0)
        ).scalar_one()
    )
    pages = min(pages, generation)
    tokens_in, tokens_out = session.execute(
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(GenerationJob.tokens_in, 0)
                    + func.coalesce(GenerationJob.cache_read_tokens, 0)
                    + func.coalesce(GenerationJob.cache_write_tokens, 0)
                ),
                0,
            ),
            func.coalesce(func.sum(GenerationJob.tokens_out), 0),
        ).where(*month_jobs)
    ).one()
    failed = _count(
        session,
        GenerationJob.status == "failed",
        GenerationJob.finished_at >= since,
        GenerationJob.user_id.not_in(tests),
        column=GenerationJob.id,
    )
    test_accounts = _count(session, User.payments_sandbox.is_(True))

    local_day = func.date(func.timezone(TZ_NAME, Review.reviewed_at))
    start_day = now.astimezone(TZ).date() - timedelta(days=13)
    counts = dict(
        session.execute(
            select(local_day, func.count(func.distinct(Review.user_id)))
            .where(
                Review.reviewed_at >= datetime.combine(start_day, time(0), TZ),
                Review.user_id.not_in(tests),
            )
            .group_by(local_day)
        ).all()
    )
    daily = [
        DayCount(
            day=start_day + timedelta(days=i),
            count=int(counts.get(start_day + timedelta(days=i), 0)),
        )
        for i in range(14)
    ]

    revenue = int(
        session.execute(
            select(
                func.coalesce(
                    func.sum(func.coalesce(PaymentCheckout.net_cents, PaymentCheckout.value_cents)),
                    0,
                )
            ).where(
                PaymentCheckout.environment == payments.PRODUCTION,
                PaymentCheckout.status == "paid",
                PaymentCheckout.paid_at >= month,
            )
        ).scalar_one()
    )
    audit = [
        audit_line(ev)
        for ev in session.execute(
            select(AdminEvent).order_by(AdminEvent.at.desc()).limit(5)
        ).scalars()
    ]
    share = f"{round(100 * active / accounts)}% das contas" if accounts else "nenhuma conta ainda"
    return Overview(
        days=days,
        kpis=[
            Kpi(label="Contas", value=_fmt(accounts), note=f"+{new} no período"),
            Kpi(
                label=f"Estudaram em {days} {'dia' if days == 1 else 'dias'}",
                value=_fmt(active),
                note=share,
            ),
            Kpi(label="Revisões hoje", value=_fmt(reviews_today), note="web, app e terminal"),
            Kpi(
                label="Créditos de IA no mês",
                value=_fmt(generation + chat),
                note="gastos pelas contas",
            ),
            Kpi(label="Gerações com falha", value=_fmt(failed), note="créditos devolvidos"),
            Kpi(label="Contas de teste", value=_fmt(test_accounts), note="pagam no sandbox"),
        ],
        daily_active=daily,
        spend=[
            SpendLine(label="Cards gerados", credits=generation - pages),
            SpendLine(label="Perguntas no chat", credits=chat),
            SpendLine(label="Páginas de PDF e foto", credits=pages),
        ],
        tokens_in=int(tokens_in),
        tokens_out=int(tokens_out),
        invites=invite_summaries(session, now),
        payments=_payments_with_email(session, limit=5),
        revenue_net_cents=revenue,
        audit=audit,
    )


# --------------------------------------------------------------------- contas


def accounts(
    session: Session, q: str = "", filt: str = "all", now: datetime | None = None
) -> AccountList:
    now = now or datetime.now(UTC)
    query = (
        select(User, Invite.label)
        .outerjoin(Invite, Invite.id == User.invite_id)
        .where(User.email.is_not(None))
    )
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where(
            or_(func.lower(User.email).like(like), func.lower(Invite.label).like(like))
        )
    pairs = session.execute(query.order_by(User.created_at.desc()).limit(500)).all()
    ids = [u.id for u, _ in pairs]
    period = credits.period_key(now)
    used = dict(
        session.execute(
            select(AiCreditEntry.user_id, -func.sum(AiCreditEntry.delta))
            .where(
                AiCreditEntry.user_id.in_(ids),
                AiCreditEntry.source == credits.PLAN,
                AiCreditEntry.period_key == period,
                AiCreditEntry.state != "void",
            )
            .group_by(AiCreditEntry.user_id)
        ).all()
    )
    reviews = dict(
        session.execute(
            select(Review.user_id, func.count(Review.id))
            .where(Review.user_id.in_(ids), Review.reviewed_at >= now - timedelta(days=7))
            .group_by(Review.user_id)
        ).all()
    )
    last = dict(
        session.execute(
            select(Review.user_id, func.max(Review.reviewed_at))
            .where(Review.user_id.in_(ids))
            .group_by(Review.user_id)
        ).all()
    )

    def kind(user: User) -> str:
        if user.payments_sandbox:
            return "test"
        if _paid(user, now):
            return "paid"
        if user.complimentary_until and user.complimentary_until > now:
            return "courtesy"
        return "free"

    rows: list[AccountRow] = []
    counts = {"all": 0, "free": 0, "courtesy": 0, "paid": 0, "test": 0}
    for user, invite_label in pairs:
        k = kind(user)
        counts["all"] += 1
        counts[k] += 1
        if filt != "all" and k != filt:
            continue
        plan = _plan_label(user, now)
        rows.append(
            AccountRow(
                id=user.id,
                email=user.email or "",
                invite=invite_label or "Sem convite",
                plan=plan,
                credits_used=int(used.get(user.id) or 0),
                credits_total=credits.ALLOWANCE[credits.tier_of(user, now)],
                reviews_7d=int(reviews.get(user.id, 0)),
                last_active=last.get(user.id),
                test=user.payments_sandbox,
                created_at=user.created_at,
            )
        )
    return AccountList(rows=rows, counts=counts)


def _credit_lines(session: Session, user_id: str) -> list[CreditLine]:
    grouped: dict[str, CreditLine] = {}
    for entry in credits.history(session, user_id, limit=80):
        key = f"{entry.kind}:{entry.ref}"
        line = grouped.get(key)
        if line is None:
            grouped[key] = CreditLine(
                at=entry.created_at, kind=entry.kind, note=entry.note, amount=entry.delta
            )
        else:
            line.amount += entry.delta
    return list(grouped.values())[:30]


def account_detail(session: Session, user: User, now: datetime | None = None) -> AccountDetail:
    now = now or datetime.now(UTC)
    since = now - timedelta(days=30)
    in_30 = (Review.user_id == user.id, Review.reviewed_at >= since)
    reviews = _count(session, *in_30, column=Review.id)
    days = int(
        session.execute(
            select(
                func.count(func.distinct(func.date(func.timezone(TZ_NAME, Review.reviewed_at))))
            ).where(*in_30)
        ).scalar_one()
    )
    # Onde estuda: pelo aparelho que gravou cada revisão (terminal, ou a
    # plataforma do app/navegador).
    per_device = session.execute(
        select(Review.device_id, func.count(Review.id)).where(*in_30).group_by(Review.device_id)
    ).all()
    ids = [d for d, _ in per_device]
    terminals = set(
        session.execute(
            select(TerminalCredential.device_id).where(TerminalCredential.device_id.in_(ids))
        ).scalars()
    )
    platforms = dict(
        session.execute(select(Device.id, Device.platform).where(Device.id.in_(ids))).all()
    )
    sources: dict[str, int] = {}
    for device_id, n in per_device:
        where = "terminal" if device_id in terminals else platforms.get(device_id, "outro")
        sources[where] = sources.get(where, 0) + int(n)
    invite = session.get(Invite, user.invite_id) if user.invite_id else None
    wallet = credits.wallet(session, user.id, now)
    return AccountDetail(
        id=user.id,
        email=user.email or "",
        created_at=user.created_at,
        invite=invite.label if invite else "Sem convite",
        plan=_plan_label(user, now),
        test=user.payments_sandbox,
        reviews_30d=reviews,
        days_studied_30d=days,
        cards=_count(session, Card.user_id == user.id, Card.deleted_at.is_(None), column=Card.id),
        decks=_count(session, Deck.user_id == user.id, Deck.deleted_at.is_(None), column=Deck.id),
        sources=sources,
        plan_left=wallet.plan_left,
        plan_total=wallet.plan_total,
        extra_left=wallet.extra_left,
        credits_history=_credit_lines(session, user.id),
        payments=_payments_with_email(session, PaymentCheckout.user_id == user.id, limit=30),
        audit=[
            audit_line(ev)
            for ev in session.execute(
                select(AdminEvent)
                .where(AdminEvent.target_id == user.id)
                .order_by(AdminEvent.at.desc())
                .limit(30)
            ).scalars()
        ],
    )


def adjust_credits(session: Session, user: User, amount: int, reason: str, now: datetime) -> None:
    credits.grant_extra(
        session,
        user.id,
        amount,
        ref=f"adm-{secrets.token_hex(8)}",
        note=f"Ajuste: {reason}"[:160],
        at=now,
        kind="adjustment",
    )


# ----------------------------------------------------------------- pagamentos


def payments_page(
    session: Session, environment: str, status: str = "all", now: datetime | None = None
) -> PaymentsPage:
    now = now or datetime.now(UTC)
    month = _month(now)
    env = PaymentCheckout.environment == environment
    paid_month = (env, PaymentCheckout.status == "paid", PaymentCheckout.paid_at >= month)
    net = func.coalesce(PaymentCheckout.net_cents, PaymentCheckout.value_cents)

    gross, net_total = session.execute(
        select(
            func.coalesce(func.sum(PaymentCheckout.value_cents), 0), func.coalesce(func.sum(net), 0)
        ).where(*paid_month)
    ).one()
    mix_rows = session.execute(
        select(
            PaymentCheckout.product, func.count(PaymentCheckout.id), func.coalesce(func.sum(net), 0)
        )
        .where(*paid_month)
        .group_by(PaymentCheckout.product)
    ).all()
    mix_by = {p: (int(c), int(n)) for p, c, n in mix_rows}
    mix = [
        MixLine(
            product=key,
            label=label,
            count=mix_by.get(key, (0, 0))[0],
            net_cents=mix_by.get(key, (0, 0))[1],
        )
        for key, label in (
            ("plan", "Com IA, mensal no cartão"),
            ("plan_month", "Com IA, 1 mês avulso"),
            ("essential", "Essencial, mensal no cartão"),
            ("essential_month", "Essencial, 1 mês avulso"),
        )
    ] + [
        MixLine(
            product=p.key,
            label=f"Pacote +{p.credits}" + ("" if p.for_sale else " (antigo)"),
            count=mix_by.get(p.key, (0, 0))[0],
            net_cents=mix_by.get(p.key, (0, 0))[1],
        )
        for p in PRODUCTS.values()
        if p.credits and (p.for_sale or mix_by.get(p.key, (0, 0))[0])
    ]
    packs = [p for p in PRODUCTS.values() if p.credits]
    packs_sold = sum(mix_by.get(p.key, (0, 0))[0] for p in packs)
    pack_credits = sum(p.credits * mix_by.get(p.key, (0, 0))[0] for p in packs)

    subscribers = int(
        session.execute(
            select(func.count(func.distinct(PaymentCheckout.user_id)))
            .join(User, User.id == PaymentCheckout.user_id)
            .where(
                env,
                PaymentCheckout.product.in_(SUBSCRIPTIONS),
                PaymentCheckout.status == "paid",
                or_(User.ai_plan_until > now, User.essential_until > now),
            )
        ).scalar_one()
    )
    pending_count, pending_cents = session.execute(
        select(
            func.count(PaymentCheckout.id), func.coalesce(func.sum(PaymentCheckout.value_cents), 0)
        ).where(
            env,
            PaymentCheckout.status == "pending",
            PaymentCheckout.created_at >= now - timedelta(hours=2),
        )
    ).one()
    refunds_count, refunds_cents = session.execute(
        select(
            func.count(PaymentCheckout.id), func.coalesce(func.sum(PaymentCheckout.value_cents), 0)
        ).where(env, PaymentCheckout.status == "refunded", PaymentCheckout.refunded_at >= month)
    ).one()
    hooks_month, hooks_last = session.execute(
        select(func.count(PaymentEvent.id), func.max(PaymentEvent.received_at)).where(
            PaymentEvent.environment == environment, PaymentEvent.received_at >= month
        )
    ).one()
    last_any = session.execute(
        select(func.max(PaymentEvent.received_at)).where(PaymentEvent.environment == environment)
    ).scalar_one()

    filters = {
        "paid": (PaymentCheckout.status == "paid",),
        "pending": (PaymentCheckout.status == "pending",),
        "expired": (PaymentCheckout.status.in_(("expired", "canceled")),),
        "refunded": (PaymentCheckout.status == "refunded",),
    }
    rows = _payments_with_email(session, env, *filters.get(status, ()), limit=150)

    subs_rows = session.execute(
        select(
            PaymentCheckout.user_id,
            User.email,
            PaymentCheckout.product,
            func.min(PaymentCheckout.paid_at),
            User.ai_plan_until,
            User.essential_until,
        )
        .join(User, User.id == PaymentCheckout.user_id)
        .where(
            env,
            PaymentCheckout.product.in_(("plan", "plan_month", "essential", "essential_month")),
            PaymentCheckout.status == "paid",
        )
        .group_by(
            PaymentCheckout.user_id,
            User.email,
            PaymentCheckout.product,
            User.ai_plan_until,
            User.essential_until,
        )
        .order_by(func.min(PaymentCheckout.paid_at).desc())
        .limit(100)
    ).all()
    subscriptions = [
        Subscription(
            user_id=uid,
            email=email or "",
            product=product,
            since=since,
            until=(until := ia_until if product.startswith("plan") else ess_until),
            active=bool(until and until > now),
        )
        for uid, email, product, since, ia_until, ess_until in subs_rows
    ]
    return PaymentsPage(
        environment=environment,
        revenue_net_cents=int(net_total),
        revenue_gross_cents=int(gross),
        subscribers=subscribers,
        one_month=mix_by.get("plan_month", (0, 0))[0] + mix_by.get("essential_month", (0, 0))[0],
        packs_sold=packs_sold,
        pack_credits=pack_credits,
        pending_count=int(pending_count),
        pending_cents=int(pending_cents),
        refunds_count=int(refunds_count),
        refunds_cents=int(refunds_cents),
        mix=mix,
        webhooks_month=int(hooks_month),
        webhook_last=hooks_last or last_any,
        webhook_queue=payments.webhook_queue(environment),
        rows=rows,
        subscriptions=subscriptions,
    )


# ------------------------------------------------------------------- convites


def create_invite(
    session: Session, label: str, max_uses: int | None, now: datetime
) -> tuple[Invite, str]:
    from app.invites.__main__ import new_code

    code = new_code()
    while session.execute(select(Invite.id).where(Invite.code_hash == invite_hash(code))).first():
        code = new_code()
    invite = Invite(
        id=secrets.token_hex(18),
        code_hash=invite_hash(code),
        code_hint=invite_hint(code),
        label=label.strip(),
        max_uses=max_uses,
        created_at=now,
    )
    session.add(invite)
    session.flush()
    return invite, code


def invite_people(session: Session, invite_id: str) -> list[InvitePerson]:
    cond = User.invite_id.is_(None) if not invite_id else User.invite_id == invite_id
    users = (
        session.execute(
            select(User)
            .where(cond, User.email.is_not(None))
            .order_by(User.created_at.desc())
            .limit(500)
        )
        .scalars()
        .all()
    )
    last = dict(
        session.execute(
            select(Review.user_id, func.max(Review.reviewed_at))
            .where(Review.user_id.in_([u.id for u in users]))
            .group_by(Review.user_id)
        ).all()
    )
    return [
        InvitePerson(
            id=u.id,
            email=u.email or "",
            joined=u.created_at,
            last_active=last.get(u.id),
            test=u.payments_sandbox,
        )
        for u in users
    ]


# ------------------------------------------------------------------- registro


def audit_page(session: Session, group: str = "all", now: datetime | None = None) -> AuditPage:
    now = now or datetime.now(UTC)
    since = now - timedelta(days=30)
    query = select(AdminEvent).where(AdminEvent.at >= since)
    if group in AUDIT_GROUPS:
        query = query.where(AdminEvent.action.in_(AUDIT_GROUPS[group]))
    lines = [
        audit_line(ev)
        for ev in session.execute(query.order_by(AdminEvent.at.desc()).limit(500)).scalars()
    ]
    by_action = dict(
        session.execute(
            select(AdminEvent.action, func.count(AdminEvent.id))
            .where(AdminEvent.at >= since)
            .group_by(AdminEvent.action)
        ).all()
    )
    counts = {"all": int(sum(by_action.values()))}
    for name, actions in AUDIT_GROUPS.items():
        counts[name] = int(sum(by_action.get(a, 0) for a in actions))
    denied = _count(
        session,
        AdminEvent.action == "denied",
        AdminEvent.at >= now - timedelta(hours=24),
        column=AdminEvent.id,
    )
    return AuditPage(lines=lines, counts=counts, denied_24h=denied)


def today(now: datetime) -> date:
    return now.astimezone(TZ).date()
