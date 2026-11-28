"""O que se compra no Mnemos. Preços em centavos.

O Asaas só aceita cobrança recorrente no cartão. Por isso o plano tem duas
formas: a assinatura (cartão, renova sozinha) e um mês avulso (Pix ou
cartão), que libera o plano por um mês sem renovar.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    key: str
    label: str
    price_cents: int
    credits: int  # créditos avulsos; 0 para o plano
    recurring: bool  # assinatura mensal (só cartão)
    grants_plan: bool  # libera o plano com IA


PRODUCTS: dict[str, Product] = {
    "plan": Product("plan", "Plano com IA", 2990, 0, True, True),
    "plan_month": Product("plan_month", "Plano com IA · 1 mês", 2990, 0, False, True),
    "pack_200": Product("pack_200", "+200 créditos de IA", 990, 200, False, False),
    "pack_500": Product("pack_500", "+500 créditos de IA", 1990, 500, False, False),
}
