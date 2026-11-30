"""Cupons: um preço promocional por plano, por alguns meses.

Um cupom diz quanto cada plano custa com ele (``prices``, por plano: "ia",
"essencial"), até quando o código pode ser usado (``redeem_until``) e por
quantos meses o preço vale para quem usou (``months``). Pacotes de créditos
não têm cupom.

O preço vale para a pessoa, não para uma compra: quem pagou com o cupom fica
com o preço promocional até ``benefit_until``, no cartão (a assinatura é
criada com ele e volta ao preço cheio quando o período acaba) e no Pix (cada
mês avulso comprado dentro do período sai pelo preço do cupom, sem digitar o
código de novo).
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Coupon, CouponRedemption
from app.payments.products import PRODUCTS, Product

CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,39}$")


class CouponError(Exception):
    """O código não serve para esta compra. ``reason`` vai para a tela."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def normalize(code: str | None) -> str:
    return (code or "").strip().upper()


def add_months(moment: datetime, months: int) -> datetime:
    """O mesmo dia, ``months`` meses depois (ou o último dia do mês, se não houver)."""
    month = moment.month - 1 + months
    year = moment.year + month // 12
    month = month % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def redemptions(session: Session, code: str) -> int:
    return session.execute(
        select(func.count())
        .select_from(CouponRedemption)
        .where(CouponRedemption.coupon_code == code)
    ).scalar_one()


def usable(session: Session, code: str | None, now: datetime) -> Coupon:
    """O cupom deste código, se ainda pode ser usado. Senão, ``CouponError``."""
    coupon = session.get(Coupon, normalize(code)) if normalize(code) else None
    if coupon is None or not coupon.active:
        raise CouponError("coupon_invalid")
    if now > coupon.redeem_until:
        raise CouponError("coupon_expired")
    if (
        coupon.max_redemptions is not None
        and redemptions(session, coupon.code) >= coupon.max_redemptions
    ):
        raise CouponError("coupon_exhausted")
    return coupon


def benefit(
    session: Session, user_id: str, now: datetime
) -> tuple[Coupon, CouponRedemption] | None:
    """O cupom que esta conta usou e cujo preço ainda vale."""
    row = session.execute(
        select(CouponRedemption)
        .where(CouponRedemption.user_id == user_id, CouponRedemption.benefit_until > now)
        .order_by(CouponRedemption.redeemed_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    coupon = session.get(Coupon, row.coupon_code)
    return (coupon, row) if coupon is not None else None


@dataclass(frozen=True)
class Price:
    cents: int
    coupon_code: str | None = None


def price_for(
    session: Session, user_id: str, product: Product, code: str | None, now: datetime
) -> Price:
    """Quanto esta conta paga por este produto, com o código digitado (ou sem)."""
    if normalize(code):
        coupon = usable(session, code, now)
        promo = (coupon.prices or {}).get(product.plan or "")
        if promo is None:
            raise CouponError("coupon_not_for_product")
        return Price(min(int(promo), product.price_cents), coupon.code)
    if product.plan:
        found = benefit(session, user_id, now)
        if found is not None:
            promo = (found[0].prices or {}).get(product.plan)
            if promo is not None:
                return Price(min(int(promo), product.price_cents), found[0].code)
    return Price(product.price_cents)


def redeem(session: Session, user_id: str, code: str, paid_at: datetime) -> CouponRedemption | None:
    """Registra que a conta usou o cupom (na primeira compra paga com ele)."""
    coupon = session.get(Coupon, code)
    if coupon is None:
        return None
    existing = session.execute(
        select(CouponRedemption).where(
            CouponRedemption.coupon_code == code, CouponRedemption.user_id == user_id
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    row = CouponRedemption(
        coupon_code=code,
        user_id=user_id,
        redeemed_at=paid_at,
        benefit_until=add_months(paid_at, max(1, coupon.months)),
    )
    session.add(row)
    session.flush()
    return row


def featured(session: Session, now: datetime) -> Coupon | None:
    """O cupom em destaque no site, se houver um valendo."""
    return session.execute(
        select(Coupon)
        .where(Coupon.active.is_(True), Coupon.featured.is_(True), Coupon.redeem_until >= now)
        .order_by(Coupon.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def plan_prices(coupon: Coupon) -> list[dict]:
    """Os planos do cupom com o preço cheio ao lado, para o site e a tela de compra."""
    out = []
    for tier, key, label in (("essencial", "essential", "Essencial"), ("ia", "plan", "Com IA")):
        promo = (coupon.prices or {}).get(tier)
        if promo is not None:
            out.append(
                {
                    "tier": tier,
                    "label": label,
                    "list_price_cents": PRODUCTS[key].price_cents,
                    "price_cents": int(promo),
                }
            )
    return out


def create(
    session: Session,
    *,
    code: str,
    description: str,
    prices: dict[str, int],
    redeem_until: datetime,
    months: int,
    max_redemptions: int | None,
    featured: bool,
    now: datetime,
) -> Coupon:
    """Um cupom novo, pelo painel. Em destaque, tira o destaque dos outros."""
    code = normalize(code)
    if not CODE_RE.match(code):
        raise CouponError("coupon_code_invalid")
    if session.get(Coupon, code) is not None:
        raise CouponError("coupon_exists")
    prices = {tier: int(cents) for tier, cents in prices.items() if cents is not None}
    if not prices:
        raise CouponError("coupon_without_prices")
    if featured:
        unfeature_all(session)
    coupon = Coupon(
        code=code,
        description=description.strip(),
        prices=prices,
        redeem_until=redeem_until,
        months=months,
        max_redemptions=max_redemptions,
        featured=featured,
        active=True,
        created_at=now,
    )
    session.add(coupon)
    session.flush()
    return coupon


def unfeature_all(session: Session) -> None:
    for other in session.execute(select(Coupon).where(Coupon.featured.is_(True))).scalars():
        other.featured = False


def all_coupons(session: Session) -> list[tuple[Coupon, int]]:
    """Todos os cupons, do mais novo ao mais antigo, com quantas contas usaram."""
    used = dict(
        session.execute(
            select(CouponRedemption.coupon_code, func.count()).group_by(
                CouponRedemption.coupon_code
            )
        ).all()
    )
    rows = session.execute(select(Coupon).order_by(Coupon.created_at.desc())).scalars().all()
    return [(coupon, int(used.get(coupon.code, 0))) for coupon in rows]
