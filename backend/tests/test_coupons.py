"""Cupons: o preço promocional de um plano por alguns meses, no cartão e no Pix,
criado no painel do admin e mostrado no site enquanto vale."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.main import app
from app.models import Coupon, CouponRedemption, PaymentCheckout
from app.payments import coupons
from app.payments import service as payments
from tests.test_admin import code, make_admin, open_admin
from tests.test_billing import CPF, FakeAsaas, subscriber
from tests.test_credits import member

pytestmark = pytest.mark.real_tiers
client = TestClient(app)


@pytest.fixture(autouse=True)
def asaas(monkeypatch):
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "asaas_api_key", "chave")
    monkeypatch.setattr(settings, "asaas_pix", True)
    fake = FakeAsaas()
    monkeypatch.setattr(payments, "_client", lambda environment="production": fake)
    return fake


def new_coupon(*, featured: bool = False, months: int = 6, days: int = 7, max_uses=None) -> str:
    with SessionLocal() as session:
        now = datetime.now(UTC)
        coupon = coupons.create(
            session,
            code=f"t{uuid.uuid4().hex[:8]}",
            description="Cyber Monday",
            prices={"essencial": 990, "ia": 2990},
            redeem_until=now + timedelta(days=days),
            months=months,
            max_redemptions=max_uses,
            featured=featured,
            now=now,
        )
        session.commit()
        return coupon.code


def buyer() -> tuple[str, dict]:
    user_id, headers = member()
    client.put("/v1/payments/profile", headers=headers, json={"name": "Ana Souza", "cpf": CPF})
    return user_id, headers


def pay(row_id: str, *, now: datetime | None = None, value: float | None = None) -> None:
    with SessionLocal() as session:
        row = session.get(PaymentCheckout, row_id)
        payments.handle_event(
            session,
            {
                "id": f"e{uuid.uuid4().hex}",
                "event": "PAYMENT_CONFIRMED",
                "payment": {
                    "id": row.provider_payment_id,
                    "billingType": row.billing_type or "CREDIT_CARD",
                    "value": value if value is not None else row.value_cents / 100,
                },
            },
            now=now,
        )
        session.commit()


def test_the_full_prices_and_the_coupon_prices():
    assert payments.PRODUCTS["essential"].price_cents == 1990
    assert payments.PRODUCTS["plan"].price_cents == 3990


def test_the_card_subscription_starts_at_the_coupon_price_for_six_months(asaas):
    code_ = new_coupon()
    user_id, headers = buyer()
    r = client.post(
        "/v1/payments/checkout", headers=headers, json={"product": "plan", "coupon": code_.lower()}
    )
    assert r.status_code == 200, r.text
    sub = next(c for c in asaas.calls if c[1] == "/subscriptions")
    assert sub[2]["value"] == 29.90
    pay(r.json()["id"])
    with SessionLocal() as session:
        row = session.get(PaymentCheckout, r.json()["id"])
        assert row.coupon_code == code_ and row.value_cents == 2990
        used = session.get(CouponRedemption, (code_, user_id))
        assert used is not None
        assert timedelta(days=180) < used.benefit_until - used.redeemed_at < timedelta(days=185)
    wallet = client.get("/v1/credits", headers=headers).json()
    assert wallet["coupon"]["code"] == code_
    assert {p["tier"]: p["your_price_cents"] for p in wallet["plans"]} == {
        "essencial": 990,
        "ia": 2990,
    }


def test_after_the_months_the_subscription_goes_back_to_the_full_price(asaas):
    code_ = new_coupon(months=6)
    user_id, headers = buyer()
    r = client.post(
        "/v1/payments/checkout", headers=headers, json={"product": "plan", "coupon": code_}
    )
    pay(r.json()["id"])
    with SessionLocal() as session:
        row = session.get(PaymentCheckout, r.json()["id"])
        customer, start = row.provider_customer_id, row.paid_at

    def renewal(month: int) -> None:
        with SessionLocal() as session:
            payments.handle_event(
                session,
                {
                    "id": f"e{uuid.uuid4().hex}",
                    "event": "PAYMENT_CONFIRMED",
                    "payment": {
                        "id": f"pay_{uuid.uuid4().hex[:8]}",
                        "subscription": "sub_promo",
                        "customer": customer,
                        "billingType": "CREDIT_CARD",
                        "value": 29.90,
                    },
                },
                now=coupons.add_months(start, month),
            )
            session.commit()

    updates = lambda: [c for c in asaas.calls if c[1] == "/subscriptions/sub_promo"]  # noqa: E731
    for month in range(1, 5):
        renewal(month)
    assert updates() == []
    renewal(5)  # a sexta cobrança com desconto: a próxima já é cheia
    assert updates() == [
        ("POST", "/subscriptions/sub_promo", {"value": 39.90, "updatePendingPayments": True})
    ]


def test_pix_months_keep_the_coupon_price_without_typing_it_again(asaas):
    code_ = new_coupon()
    user_id, headers = buyer()
    r = client.post(
        "/v1/payments/pix", headers=headers, json={"product": "essential_month", "coupon": code_}
    )
    assert r.status_code == 200, r.text and r.json()["value_cents"] == 990
    pay(r.json()["id"])
    again = client.post("/v1/payments/pix", headers=headers, json={"product": "essential_month"})
    assert again.json()["value_cents"] == 990
    with SessionLocal() as session:
        assert session.get(PaymentCheckout, again.json()["id"]).coupon_code == code_


def test_without_a_coupon_the_price_is_the_full_one(asaas):
    _, headers = buyer()
    r = client.post("/v1/payments/pix", headers=headers, json={"product": "plan_month"})
    assert r.json()["value_cents"] == 3990


def test_a_bad_expired_or_used_up_coupon_is_refused():
    user_id, headers = buyer()
    r = client.post(
        "/v1/payments/checkout", headers=headers, json={"product": "plan", "coupon": "NAOEXISTE"}
    )
    assert r.status_code == 422 and r.json()["detail"] == "coupon_invalid"
    expired = new_coupon(days=-1)
    r = client.get(f"/v1/payments/coupon/{expired}", headers=headers)
    assert r.status_code == 422 and r.json()["detail"] == "coupon_expired"
    subscriber(user_id)
    ok = new_coupon()
    r = client.post(
        "/v1/payments/checkout", headers=headers, json={"product": "pack_150", "coupon": ok}
    )
    assert r.status_code == 422 and r.json()["detail"] == "coupon_not_for_product"
    single = new_coupon(max_uses=1)
    with SessionLocal() as session:
        coupons.redeem(session, user_id, single, datetime.now(UTC))
        session.commit()
    _, other = buyer()
    r = client.get(f"/v1/payments/coupon/{single}", headers=other)
    assert r.status_code == 422 and r.json()["detail"] == "coupon_exhausted"


def test_the_site_shows_the_featured_promotion_without_signing_in():
    code_ = new_coupon(featured=True)
    promo = client.get("/v1/payments/promo").json()
    assert promo["code"] == code_ and promo["months"] == 6
    assert {p["tier"]: (p["list_price_cents"], p["price_cents"]) for p in promo["plans"]} == {
        "essencial": (1990, 990),
        "ia": (3990, 2990),
    }
    with SessionLocal() as session:
        featured = session.execute(select(Coupon).where(Coupon.featured.is_(True))).scalars()
        assert [c.code for c in featured] == [code_]


def test_the_admin_creates_and_turns_off_a_coupon(monkeypatch):
    _, headers, secret = make_admin(monkeypatch)
    admin = open_admin(headers, secret)
    name = f"CYBER{uuid.uuid4().hex[:4].upper()}"
    r = client.post(
        "/v1/admin/coupons",
        headers=admin,
        json={
            "coupon": name.lower(),
            "description": "Cyber Monday",
            "essencial_cents": 990,
            "ia_cents": 2990,
            "redeem_until": (datetime.now(UTC) + timedelta(days=7)).date().isoformat(),
            "months": 6,
            "featured": True,
            "code": code(secret),
        },
    )
    assert r.status_code == 200, r.text
    made = next(c for c in r.json()["coupons"] if c["coupon"] == name)
    assert made["ia_cents"] == 2990 and made["ia_list_cents"] == 3990 and made["used"] == 0
    _, user_headers = buyer()
    assert client.get(f"/v1/payments/coupon/{name}", headers=user_headers).status_code == 200
    r = client.post(
        f"/v1/admin/coupons/{name}", headers=admin, json={"active": False, "code": code(secret)}
    )
    assert not next(c for c in r.json()["coupons"] if c["coupon"] == name)["active"]
    assert client.get(f"/v1/payments/coupon/{name}", headers=user_headers).status_code == 422
