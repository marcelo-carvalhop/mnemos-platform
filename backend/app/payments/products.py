"""O que se compra no Mnemos. Preços em centavos.

Dois planos pagos, cada um em duas formas: a assinatura (cartão, renova
sozinha; o Asaas só aceita recorrência no cartão) e um mês avulso (Pix ou
cartão), que libera o plano por um mês sem renovar. E pacotes de créditos.
"""

from __future__ import annotations

from dataclasses import dataclass

IA = "ia"
ESSENTIAL = "essencial"


@dataclass(frozen=True)
class Product:
    key: str
    label: str
    price_cents: int
    credits: int  # créditos avulsos; 0 para os planos
    recurring: bool  # assinatura mensal (só cartão)
    plan: str | None  # o plano que libera: "ia", "essencial" ou nenhum

    @property
    def grants_plan(self) -> bool:
        return self.plan is not None


PRODUCTS: dict[str, Product] = {
    "plan": Product("plan", "Plano com IA", 3990, 0, True, IA),
    "plan_month": Product("plan_month", "Plano com IA · 1 mês", 3990, 0, False, IA),
    "essential": Product("essential", "Plano Essencial", 1990, 0, True, ESSENTIAL),
    "essential_month": Product(
        "essential_month", "Plano Essencial · 1 mês", 1990, 0, False, ESSENTIAL
    ),
    "pack_200": Product("pack_200", "+200 créditos de IA", 990, 200, False, None),
    "pack_500": Product("pack_500", "+500 créditos de IA", 1990, 500, False, None),
}

# As assinaturas: cobranças dos meses seguintes renovam o plano delas.
SUBSCRIPTIONS = tuple(key for key, p in PRODUCTS.items() if p.recurring)
