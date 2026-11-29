import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { AdminApi, STATUS, adminProblem, brl, when, type AccountDetail } from './admin-api';

const SOURCES: Record<string, string> = {
  web: 'web',
  android: 'app',
  ios: 'app',
  terminal: 'terminal',
  outro: 'outro',
};

@Component({
  selector: 'app-admin-account',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, FormsModule],
  styleUrl: './admin.css',
  template: `
    <a class="btn" routerLink="/admin/contas" style="margin-bottom: 16px">‹ Contas</a>

    @if (data(); as d) {
      <header class="head">
        <div>
          <h1>{{ d.email }}</h1>
          <span class="muted">criada {{ when(d.created_at) }} · {{ d.invite }}</span>
        </div>
        <div class="pills">
          <span class="tag plan">{{ d.plan.toUpperCase() }}</span>
          @if (d.test) {
            <span class="tag test">CONTA DE TESTE · SANDBOX</span>
          } @else {
            <span class="tag prod">PAGAMENTOS EM PRODUÇÃO</span>
          }
        </div>
      </header>

      <div class="stack">
        <section class="kpis" aria-label="Uso">
          <div class="kpi">
            <span class="label">Revisões em 30 dias</span>
            <span class="value">{{ d.reviews_30d }}</span>
            <span class="sub">estudou {{ d.days_studied_30d }} dos 30 dias</span>
          </div>
          <div class="kpi">
            <span class="label">Cards</span>
            <span class="value">{{ d.cards }}</span>
            <span class="sub">em {{ d.decks }} {{ d.decks === 1 ? 'baralho' : 'baralhos' }}</span>
          </div>
          <div class="kpi">
            <span class="label">Créditos de IA</span>
            <span class="value">{{ d.plan_left + d.extra_left }}</span>
            <span class="sub">{{ d.plan_left }} do plano · {{ d.extra_left }} comprados</span>
          </div>
          <div class="kpi">
            <span class="label">Onde estuda (30 dias)</span>
            <span class="value" style="font-size: 22px">{{ where() }}</span>
            <span class="sub">{{ whereDetail() }}</span>
          </div>
        </section>

        <section class="panel" [style.border-color]="d.test ? 'var(--mn-terracotta)' : null">
          <div class="panel-head" style="align-items: flex-start">
            <div class="stack" style="gap: 8px; flex: 1 1 380px">
              <h2>Conta de teste</h2>
              <p class="lede">
                @if (d.test) {
                  Esta conta paga no sandbox do Asaas: nada é cobrado de verdade. O que ela compra
                  ou gasta fica fora da receita e dos números de uso. A pessoa não vê diferença
                  nenhuma.
                } @else {
                  Hoje esta conta paga no Asaas de produção, com dinheiro de verdade. Como conta de
                  teste, as próximas compras vão para o sandbox e ficam fora da receita e dos
                  números de uso.
                }
              </p>
            </div>
            @if (mode() !== 'test') {
              <button type="button" class="btn" [class.primary]="!d.test" (click)="open('test')">
                {{ d.test ? 'Voltar para produção' : 'Marcar como conta de teste' }}
              </button>
            }
          </div>
          @if (mode() === 'test') {
            <form class="confirm" (submit)="saveTest($event)">
              <p class="lede">
                <strong>{{
                  d.test ? 'Voltar esta conta para produção?' : 'Marcar esta conta como teste?'
                }}</strong>
                {{
                  d.test
                    ? 'As próximas compras serão cobradas de verdade. Compras já abertas terminam no sandbox.'
                    : 'Compras já abertas terminam em produção. Só as próximas vão para o sandbox.'
                }}
              </p>
              <div class="fields">
                <label class="field"
                  >Digite o e-mail da conta
                  <input
                    name="email"
                    autocomplete="off"
                    [(ngModel)]="typed"
                    [placeholder]="d.email"
                /></label>
                <label class="field"
                  >Motivo (vai para o registro)
                  <input
                    name="reason"
                    [(ngModel)]="reason"
                    placeholder="Ex.: testar a compra de créditos"
                /></label>
                <label class="field"
                  >Código do autenticador
                  <input
                    class="code"
                    name="code"
                    inputmode="numeric"
                    autocomplete="one-time-code"
                    maxlength="6"
                    placeholder="000000"
                    [(ngModel)]="code"
                /></label>
              </div>
              @if (problem(); as p) {
                <p class="problem" role="alert">{{ p }}</p>
              }
              <div class="actions" style="justify-content: flex-end">
                <button type="button" class="btn" (click)="close()">Cancelar</button>
                <button
                  type="submit"
                  class="btn"
                  [class.danger]="!d.test"
                  [class.primary]="d.test"
                  [disabled]="busy() || !testValid()"
                >
                  {{ d.test ? 'Voltar para produção' : 'Marcar como teste' }}
                </button>
              </div>
            </form>
          }
        </section>

        <div class="two">
          <section class="panel">
            <div class="panel-head">
              <h2>Uso de IA</h2>
              @if (mode() !== 'credits') {
                <button type="button" class="btn" (click)="open('credits')">
                  Devolver créditos
                </button>
              }
            </div>
            @if (mode() === 'credits') {
              <form class="confirm" (submit)="saveCredits($event)">
                <p class="lede">
                  Os créditos entram como comprados (não expiram) e aparecem no extrato da pessoa
                  como ajuste.
                </p>
                <div class="fields">
                  <label class="field"
                    >Quantos créditos
                    <input
                      name="amount"
                      inputmode="numeric"
                      [(ngModel)]="amount"
                      placeholder="Ex.: 24"
                  /></label>
                  <label class="field"
                    >Motivo
                    <input name="creason" [(ngModel)]="reason" placeholder="Ex.: PDF lido errado"
                  /></label>
                  <label class="field"
                    >Código do autenticador
                    <input
                      class="code"
                      name="ccode"
                      inputmode="numeric"
                      maxlength="6"
                      placeholder="000000"
                      [(ngModel)]="code"
                  /></label>
                </div>
                @if (problem(); as p) {
                  <p class="problem" role="alert">{{ p }}</p>
                }
                <div class="actions" style="justify-content: flex-end">
                  <button type="button" class="btn" (click)="close()">Cancelar</button>
                  <button type="submit" class="btn primary" [disabled]="busy() || !creditsValid()">
                    Devolver
                  </button>
                </div>
              </form>
            }
            @for (x of d.credits_history; track $index) {
              <div class="list-line">
                <span class="mono" style="width: 90px">{{ when(x.at) }}</span>
                <span class="grow">{{ kind(x.kind) }}{{ x.note ? ' · ' + x.note : '' }}</span>
                <span class="num muted">{{ x.amount > 0 ? '+' : '' }}{{ x.amount }}</span>
              </div>
            } @empty {
              <p class="note">Ainda não usou a IA.</p>
            }
          </section>

          <section class="panel">
            <h2>Pagamentos</h2>
            @for (p of d.payments; track p.id) {
              <div class="list-line">
                <span class="mono" style="width: 90px">{{ when(p.at) }}</span>
                <span class="grow">{{ p.label }}</span>
                <span
                  class="tag"
                  [class.test]="p.environment === 'sandbox'"
                  [class.prod]="p.environment !== 'sandbox'"
                  >{{ p.environment === 'sandbox' ? 'SANDBOX' : 'PRODUÇÃO' }}</span
                >
                <span [class]="'tag ' + status(p.status).tone">{{ status(p.status).label }}</span>
                <span class="num" style="width: 72px">{{ brl(p.value_cents) }}</span>
              </div>
            } @empty {
              <p class="note">Nenhuma compra.</p>
            }
          </section>
        </div>

        <section class="panel">
          <h2>Registro desta conta</h2>
          @for (a of d.audit; track $index) {
            <div class="list-line">
              <span class="mono" style="width: 110px">{{ when(a.at) }}</span>
              <span class="grow">{{ a.actor }}: {{ a.detail }}</span>
            </div>
          } @empty {
            <p class="note">Nenhuma ação de admin sobre esta conta.</p>
          }
        </section>
      </div>
    } @else if (missing()) {
      <p class="problem">Conta não encontrada.</p>
    } @else {
      <p class="loading">Carregando…</p>
    }
  `,
})
export class AdminAccount {
  private readonly api = inject(AdminApi);
  private readonly id = inject(ActivatedRoute).snapshot.paramMap.get('id') ?? '';
  protected readonly data = signal<AccountDetail | null>(null);
  protected readonly missing = signal(false);
  protected readonly mode = signal<'none' | 'test' | 'credits'>('none');
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);
  protected readonly brl = brl;
  protected readonly when = when;
  protected typed = '';
  protected reason = '';
  protected code = '';
  protected amount = '';

  protected readonly where = computed(() => {
    const s = this.data()?.sources ?? {};
    const names = [...new Set(Object.keys(s).map((k) => SOURCES[k] ?? k))];
    return names.length ? names.join(', ') : '—';
  });
  protected readonly whereDetail = computed(() => {
    const s = this.data()?.sources ?? {};
    return (
      Object.entries(s)
        .map(([k, n]) => `${SOURCES[k] ?? k}: ${n}`)
        .join(' · ') || 'nenhuma revisão'
    );
  });

  constructor() {
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      this.data.set(await this.api.account(this.id));
    } catch {
      this.missing.set(true);
    }
  }

  protected testValid(): boolean {
    return (
      this.typed.trim().toLowerCase() === (this.data()?.email ?? '').toLowerCase() &&
      this.reason.trim().length >= 3 &&
      /^\d{6}$/.test(this.code)
    );
  }

  protected creditsValid(): boolean {
    const n = Number(this.amount);
    return (
      Number.isInteger(n) &&
      n >= 1 &&
      n <= 1000 &&
      this.reason.trim().length >= 3 &&
      /^\d{6}$/.test(this.code)
    );
  }

  protected open(mode: 'test' | 'credits'): void {
    this.typed = '';
    this.reason = '';
    this.code = '';
    this.amount = '';
    this.problem.set(null);
    this.mode.set(mode);
  }

  protected close(): void {
    this.mode.set('none');
    this.problem.set(null);
  }

  protected async saveTest(event: Event): Promise<void> {
    event.preventDefault();
    const d = this.data();
    if (!d || !this.testValid() || this.busy()) return;
    await this.run(() =>
      this.api.setTestMode(d.id, {
        enabled: !d.test,
        email: this.typed.trim(),
        reason: this.reason.trim(),
        code: this.code,
      }),
    );
  }

  protected async saveCredits(event: Event): Promise<void> {
    event.preventDefault();
    const d = this.data();
    if (!d || !this.creditsValid() || this.busy()) return;
    await this.run(() =>
      this.api.giveCredits(d.id, {
        amount: Number(this.amount),
        reason: this.reason.trim(),
        code: this.code,
      }),
    );
  }

  private async run(action: () => Promise<AccountDetail>): Promise<void> {
    this.busy.set(true);
    this.problem.set(null);
    try {
      this.data.set(await action());
      this.mode.set('none');
    } catch (e) {
      this.problem.set(adminProblem(e));
    } finally {
      this.busy.set(false);
    }
  }

  protected kind(k: string): string {
    return (
      {
        generation: 'Cards gerados',
        chat: 'Pergunta à IA',
        purchase: 'Compra',
        refund: 'Reembolso',
        adjustment: 'Ajuste de admin',
      }[k] ?? k
    );
  }

  protected status(s: string) {
    return STATUS[s] ?? { label: s.toUpperCase(), tone: 'muted' };
  }
}
