import { HttpClient, HttpErrorResponse, HttpHeaders } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from '../../core/config';
import { Session } from '../../core/session';

/**
 * O admin conversa com `/v1/admin`. Para quem não é admin, o servidor responde
 * 404 em tudo, como se a rota não existisse; inclusive quando o login venceu.
 * Por isso um 404 renova o login uma vez antes de concluir "não é admin".
 *
 * A sessão de admin (aberta com o código do autenticador) vai no header
 * `X-Admin-Session` e fica guardada neste navegador até sair.
 */
export type AdminState = 'checking' | 'locked' | 'open' | 'denied';

export interface Kpi {
  label: string;
  value: string;
  note: string;
}
export interface AuditLine {
  at: string;
  action: string;
  actor: string;
  target: string;
  detail: string;
  ip: string;
  user_agent: string;
}
export interface PaymentLine {
  id: string;
  at: string;
  user_id: string;
  email: string;
  product: string;
  label: string;
  method: string | null;
  status: string;
  environment: string;
  value_cents: number;
  net_cents: number | null;
  credits: number;
  paid_at: string | null;
  refunded_at: string | null;
  provider_ref: string | null;
}
export interface InviteSummary {
  id: string;
  label: string;
  hint: string;
  people: number;
  active: number;
  paying: number;
  credits: number;
  max_uses: number | null;
  created_at: string | null;
  revoked: boolean;
}
export interface Overview {
  days: number;
  kpis: Kpi[];
  daily_active: { day: string; count: number }[];
  spend: { label: string; credits: number }[];
  tokens_in: number;
  tokens_out: number;
  invites: InviteSummary[];
  payments: PaymentLine[];
  revenue_net_cents: number;
  audit: AuditLine[];
}
export interface AccountRow {
  id: string;
  email: string;
  invite: string;
  plan: string;
  credits_used: number;
  credits_total: number;
  reviews_7d: number;
  last_active: string | null;
  test: boolean;
  created_at: string;
}
export interface AccountDetail {
  id: string;
  email: string;
  created_at: string;
  invite: string;
  plan: string;
  test: boolean;
  reviews_30d: number;
  days_studied_30d: number;
  cards: number;
  decks: number;
  sources: Record<string, number>;
  plan_left: number;
  plan_total: number;
  extra_left: number;
  credits_history: { at: string; kind: string; note: string; amount: number }[];
  payments: PaymentLine[];
  audit: AuditLine[];
}
export interface PaymentsPage {
  environment: string;
  revenue_net_cents: number;
  revenue_gross_cents: number;
  subscribers: number;
  one_month: number;
  packs_sold: number;
  pack_credits: number;
  pending_count: number;
  pending_cents: number;
  refunds_count: number;
  refunds_cents: number;
  mix: { product: string; label: string; count: number; net_cents: number }[];
  webhooks_month: number;
  webhook_last: string | null;
  webhook_queue: string;
  rows: PaymentLine[];
  subscriptions: {
    user_id: string;
    email: string;
    product: string;
    since: string | null;
    until: string | null;
    active: boolean;
  }[];
}
export interface CouponSummary {
  coupon: string;
  description: string;
  essencial_cents: number | null;
  ia_cents: number | null;
  essencial_list_cents: number;
  ia_list_cents: number;
  redeem_until: string;
  months: number;
  max_redemptions: number | null;
  used: number;
  featured: boolean;
  active: boolean;
  expired: boolean;
  created_at: string;
}

export interface CouponCreate {
  coupon: string;
  description: string;
  essencial_cents: number | null;
  ia_cents: number | null;
  /** "2026-12-07": último dia em que o código pode ser usado. */
  redeem_until: string;
  months: number;
  max_redemptions: number | null;
  featured: boolean;
  code: string;
}

export interface InvitePerson {
  id: string;
  email: string;
  joined: string;
  last_active: string | null;
  test: boolean;
}

const STORE = 'mnemos.admin-session';

function load(): string | null {
  try {
    return localStorage.getItem(STORE);
  } catch {
    return null;
  }
}

function save(token: string | null): void {
  try {
    if (token) localStorage.setItem(STORE, token);
    else localStorage.removeItem(STORE);
  } catch {
    /* sem armazenamento: vale só até recarregar */
  }
}

/** O motivo de uma recusa, em português. */
export function adminProblem(error: unknown): string {
  if (error instanceof HttpErrorResponse) {
    const detail = (error.error as { detail?: unknown } | null)?.detail;
    if (detail === 'wrong_code') return 'Código errado. Confira o autenticador e tente de novo.';
    if (detail === 'code_locked')
      return 'Muitos códigos errados. Espere 10 minutos antes de tentar de novo.';
    if (detail === 'email_mismatch') return 'O e-mail digitado não é o desta conta.';
    if (detail === 'coupon_exists') return 'Já existe um cupom com esse código.';
    if (detail === 'coupon_code_invalid')
      return 'O código do cupom usa só letras, números, - e _ (de 3 a 40).';
    if (detail === 'coupon_without_prices') return 'Dê o preço de pelo menos um plano.';
    if (error.status === 0) return 'Sem conexão com o servidor.';
    if (error.status === 422) return 'Confira os campos.';
  }
  return 'Não deu certo agora. Tente de novo.';
}

@Injectable({ providedIn: 'root' })
export class AdminApi {
  private readonly http = inject(HttpClient);
  private readonly base = `${inject(API_BASE_URL)}/v1/admin`;
  private readonly session = inject(Session);
  private token = load();

  readonly state = signal<AdminState>('checking');
  readonly email = signal('');

  private headers(): HttpHeaders {
    return this.token ? new HttpHeaders({ 'X-Admin-Session': this.token }) : new HttpHeaders();
  }

  /** GET/POST com a sessão de admin; 401 fecha a porta (pede o código de novo). */
  private async call<T>(method: 'GET' | 'POST', path: string, body?: unknown): Promise<T> {
    const run = () =>
      firstValueFrom(
        method === 'GET'
          ? this.http.get<T>(`${this.base}${path}`, { headers: this.headers() })
          : this.http.post<T>(`${this.base}${path}`, body ?? {}, { headers: this.headers() }),
      );
    try {
      return await run();
    } catch (e) {
      if (e instanceof HttpErrorResponse && e.status === 404 && path === '/me') {
        // Pode ser só o login vencido: renova uma vez e pergunta de novo.
        if (await this.session.refreshOnce()) return run();
      }
      if (e instanceof HttpErrorResponse && e.status === 401) {
        this.token = null;
        save(null);
        this.state.set('locked');
      }
      throw e;
    }
  }

  async check(): Promise<void> {
    this.state.set('checking');
    try {
      const me = await this.call<{ email: string }>('GET', '/me');
      this.email.set(me.email);
      this.state.set('open');
    } catch (e) {
      if (e instanceof HttpErrorResponse && e.status === 401) this.state.set('locked');
      else this.state.set('denied');
    }
  }

  async enter(code: string): Promise<void> {
    const opened = await firstValueFrom(
      this.http.post<{ token: string; email: string }>(`${this.base}/session`, { code }),
    );
    this.token = opened.token;
    save(opened.token);
    this.email.set(opened.email);
    this.state.set('open');
  }

  async leave(): Promise<void> {
    try {
      await this.call('POST', '/logout');
    } finally {
      this.token = null;
      save(null);
      this.state.set('locked');
    }
  }

  overview(days: number) {
    return this.call<Overview>('GET', `/overview?days=${days}`);
  }
  accounts(q: string, filter: string) {
    const params = new URLSearchParams({ q, filter });
    return this.call<{ rows: AccountRow[]; counts: Record<string, number> }>(
      'GET',
      `/accounts?${params}`,
    );
  }
  account(id: string) {
    return this.call<AccountDetail>('GET', `/accounts/${encodeURIComponent(id)}`);
  }
  setTestMode(id: string, body: { enabled: boolean; email: string; reason: string; code: string }) {
    return this.call<AccountDetail>('POST', `/accounts/${encodeURIComponent(id)}/test-mode`, body);
  }
  giveCredits(id: string, body: { amount: number; reason: string; code: string }) {
    return this.call<AccountDetail>('POST', `/accounts/${encodeURIComponent(id)}/credits`, body);
  }
  payments(environment: string, status: string) {
    return this.call<PaymentsPage>('GET', `/payments?environment=${environment}&status=${status}`);
  }
  invites() {
    return this.call<{ invites: InviteSummary[] }>('GET', '/invites');
  }
  createInvite(body: { label: string; max_uses: number | null; code: string }) {
    return this.call<{ invite: InviteSummary; invite_code: string }>('POST', '/invites', body);
  }
  revokeInvite(id: string, code: string) {
    return this.call<{ invites: InviteSummary[] }>('POST', `/invites/${id}/revoke`, { code });
  }
  invitePeople(id: string) {
    return this.call<{ people: InvitePerson[] }>('GET', `/invites/${id || 'none'}/people`);
  }
  coupons() {
    return this.call<{ coupons: CouponSummary[] }>('GET', '/coupons');
  }
  createCoupon(body: CouponCreate) {
    return this.call<{ coupons: CouponSummary[] }>('POST', '/coupons', body);
  }
  updateCoupon(coupon: string, body: { active?: boolean; featured?: boolean; code: string }) {
    return this.call<{ coupons: CouponSummary[] }>(
      'POST',
      `/coupons/${encodeURIComponent(coupon)}`,
      body,
    );
  }
  audit(type: string) {
    return this.call<{ lines: AuditLine[]; counts: Record<string, number>; denied_24h: number }>(
      'GET',
      `/audit?type=${type}`,
    );
  }
}

/** "R$ 9,90". */
export function brl(cents: number | null | undefined): string {
  return ((cents ?? 0) / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

/** "hoje 14:20", "ontem 22:13", "25 nov". */
export function when(at: string | null | undefined): string {
  if (!at) return '—';
  const d = new Date(at);
  const now = new Date();
  const time = d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  if (d.toDateString() === now.toDateString()) return `hoje ${time}`;
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return `ontem ${time}`;
  return d.toLocaleDateString('pt-BR', { day: 'numeric', month: 'short' }).replace('.', '');
}

/** "há 3 dias", para última atividade. */
export function ago(at: string | null | undefined): string {
  if (!at) return 'nunca';
  const days = Math.floor((Date.now() - new Date(at).getTime()) / 86_400_000);
  if (days <= 0) return 'hoje';
  if (days === 1) return 'ontem';
  return `há ${days} dias`;
}

export const STATUS: Record<string, { label: string; tone: string }> = {
  paid: { label: 'PAGO', tone: 'ok' },
  pending: { label: 'AGUARDANDO', tone: 'info' },
  expired: { label: 'EXPIROU', tone: 'muted' },
  canceled: { label: 'CANCELADO', tone: 'muted' },
  refunded: { label: 'REEMBOLSADO', tone: 'neutral' },
};
