import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { toFailure } from './api';
import { API_BASE_URL } from './config';

export interface CreditLine {
  at: string;
  note: string;
  kind: 'generation' | 'chat' | 'purchase' | string;
  amount: number;
  pending: boolean;
}

export interface CreditPack {
  product: 'pack_200' | 'pack_500';
  credits: number;
  price_cents: number;
  label: string;
}

export interface PlanOffer {
  tier: 'essencial' | 'ia';
  label: string;
  price_cents: number;
  monthly_credits: number;
  subscription: Product;
  one_month: Product;
  /** O preço para esta conta enquanto um cupom que ela usou vale. */
  your_price_cents?: number | null;
}

/** Um cupom e o preço de cada plano com ele (o site e a tela de compra). */
export interface CouponOffer {
  code: string;
  description: string;
  months: number;
  redeem_until: string;
  plans: {
    tier: 'essencial' | 'ia';
    label: string;
    list_price_cents: number;
    price_cents: number;
  }[];
}

export interface Wallet {
  /** "gratis", "essencial" ou "ia". */
  tier: 'gratis' | 'essencial' | 'ia';
  /** Quantos baralhos o plano permite; null é sem limite. */
  deck_limit: number | null;
  complimentary_until: string | null;
  essential_until: string | null;
  plans: PlanOffer[];
  /** Assinatura no cartão: qual, se ainda renova. */
  subscription_product: Product | null;
  subscription_renews: boolean;
  renewal_canceled_at: string | null;
  has_plan: boolean;
  plan_total: number;
  plan_used: number;
  plan_left: number;
  extra_left: number;
  total_left: number;
  renews_on: string;
  plan_until: string | null;
  costs: { per_card: number; per_page: number; per_question: number };
  packs: CreditPack[];
  plan_price_cents: number;
  pix: boolean;
  history: CreditLine[];
  /** O cupom que esta conta usou, enquanto o preço dele vale. */
  coupon?: { code: string; until: string } | null;
}

export interface PaymentProfile {
  ready: boolean;
  name: string | null;
  /** Mascarado: "***.982.247-**". */
  cpf: string | null;
}

export interface PixCharge {
  id: string;
  /** PNG em base64. */
  qr_png: string;
  /** O "copia e cola". */
  payload: string;
  expires_at: string | null;
  value_cents: number;
}

export type Product =
  'plan' | 'plan_month' | 'essential' | 'essential_month' | 'pack_200' | 'pack_500';

/**
 * A carteira de IA: saldo, preços e extrato, e o caminho para comprar.
 *
 * O saldo mora num sinal só, que a barra lateral, Criar e o chat leem; quem
 * gasta créditos chama `refresh()` depois, e todo mundo vê o número novo.
 */
@Injectable({ providedIn: 'root' })
export class Credits {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = inject(API_BASE_URL);

  readonly wallet = signal<Wallet | null>(null);

  async refresh(): Promise<Wallet | null> {
    try {
      const w = await firstValueFrom(this.http.get<Wallet>(`${this.baseUrl}/v1/credits`));
      this.wallet.set(w);
      return w;
    } catch {
      return this.wallet();
    }
  }

  /** Cria o pagamento no Asaas e devolve o link da página dele. */
  async checkout(product: Product, coupon?: string | null): Promise<{ id: string; link: string }> {
    try {
      return await firstValueFrom(
        this.http.post<{ id: string; link: string }>(`${this.baseUrl}/v1/payments/checkout`, {
          product,
          coupon: coupon || null,
        }),
      );
    } catch (e) {
      throw toFailure(e);
    }
  }

  /** Para de renovar; o plano vale até o fim do que foi pago. */
  async cancelRenewal(): Promise<string | null> {
    try {
      const r = await firstValueFrom(
        this.http.post<{ plan_until: string | null }>(
          `${this.baseUrl}/v1/payments/subscription/cancel`,
          {},
        ),
      );
      await this.refresh();
      return r.plan_until;
    } catch (e) {
      throw toFailure(e);
    }
  }

  /** Nome e CPF guardados para cobrar (o CPF volta mascarado). */
  async profile(): Promise<PaymentProfile> {
    try {
      return await firstValueFrom(
        this.http.get<PaymentProfile>(`${this.baseUrl}/v1/payments/profile`),
      );
    } catch (e) {
      throw toFailure(e);
    }
  }

  async saveProfile(name: string, cpf: string): Promise<PaymentProfile> {
    try {
      return await firstValueFrom(
        this.http.put<PaymentProfile>(`${this.baseUrl}/v1/payments/profile`, { name, cpf }),
      );
    } catch (e) {
      throw toFailure(e);
    }
  }

  /** Cria a cobrança Pix e devolve o QR para mostrar aqui mesmo. */
  async startPix(product: Product, coupon?: string | null): Promise<PixCharge> {
    try {
      return await firstValueFrom(
        this.http.post<PixCharge>(`${this.baseUrl}/v1/payments/pix`, {
          product,
          coupon: coupon || null,
        }),
      );
    } catch (e) {
      throw toFailure(e);
    }
  }

  /** Confere um código: devolve os preços com ele, ou falha com o motivo. */
  async checkCoupon(code: string): Promise<CouponOffer> {
    try {
      return await firstValueFrom(
        this.http.get<CouponOffer>(
          `${this.baseUrl}/v1/payments/coupon/${encodeURIComponent(code.trim())}`,
        ),
      );
    } catch (e) {
      throw toFailure(e);
    }
  }

  /** A promoção em destaque no site, se houver (não precisa de conta). */
  async promo(): Promise<CouponOffer | null> {
    try {
      return await firstValueFrom(
        this.http.get<CouponOffer | null>(`${this.baseUrl}/v1/payments/promo`),
      );
    } catch {
      return null;
    }
  }

  async checkoutStatus(id: string): Promise<{ status: string; product: string; credits: number }> {
    return firstValueFrom(
      this.http.get<{ status: string; product: string; credits: number }>(
        `${this.baseUrl}/v1/payments/checkout/${id}`,
      ),
    );
  }
}

/** Por que um cupom não serviu, em palavras da pessoa. */
export function couponProblem(reason: string | null | undefined): string {
  switch (reason) {
    case 'coupon_expired':
      return 'Este cupom já expirou.';
    case 'coupon_exhausted':
      return 'Este cupom já foi usado o máximo de vezes.';
    case 'coupon_not_for_product':
      return 'Este cupom vale só para os planos.';
    default:
      return 'Não encontrei este cupom. Confira o código.';
  }
}

/** "R$ 9,90". */
export function brl(cents: number): string {
  return (cents / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

/**
 * O saldo que precisa haver para gerar: só a leitura do PDF ou da foto, que
 * é a parte cara. Os cards que passarem do saldo saem de graça.
 */
/** Créditos por página de PDF ou foto lida (o mesmo do servidor). */
export const CREDITS_PER_PAGE = 2;

export function requiredToGenerate(source: string, ranges?: number[][] | null): number {
  if (source === 'photo') return CREDITS_PER_PAGE;
  if (source !== 'pdf') return 0;
  const pages = (ranges ?? []).reduce((sum, [a, b]) => sum + Math.max(0, b - a + 1), 0);
  return Math.min(pages || 100, 100) * CREDITS_PER_PAGE;
}
