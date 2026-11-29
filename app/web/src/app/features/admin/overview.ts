import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AdminApi, STATUS, brl, when, type Overview } from './admin-api';

@Component({
  selector: 'app-admin-overview',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  styleUrl: './admin.css',
  template: `
    <header class="head">
      <div>
        <span class="eyebrow">Produção · contas de teste ficam de fora</span>
        <h1>Visão geral</h1>
      </div>
      <div class="segment" role="group" aria-label="Período">
        @for (p of periods; track p.days) {
          <button type="button" [class.on]="days() === p.days" (click)="load(p.days)">
            {{ p.label }}
          </button>
        }
      </div>
    </header>

    @if (data(); as d) {
      <div class="stack">
        <section class="kpis" aria-label="Números do período">
          @for (k of d.kpis; track k.label) {
            <div class="kpi">
              <span class="label">{{ k.label }}</span>
              <span class="value">{{ k.value }}</span>
              <span class="sub">{{ k.note }}</span>
            </div>
          }
        </section>

        <div class="two">
          <section class="panel">
            <div class="panel-head">
              <h2>Contas que estudaram, por dia</h2>
              <span class="note">últimos 14 dias</span>
            </div>
            <div class="chart" role="img" [attr.aria-label]="chartLabel()">
              @for (bar of bars(); track bar.day) {
                <div class="col">
                  <span class="n">{{ bar.count }}</span>
                  <span class="b" [class.today]="$last" [style.height.%]="bar.h"></span>
                </div>
              }
            </div>
            <div class="row mono">
              <span>{{ firstDay() }}</span
              ><span>hoje</span>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2>Para onde vão os créditos de IA</h2>
              <span class="note">este mês</span>
            </div>
            @for (s of d.spend; track s.label) {
              <div class="stack" style="gap: 6px">
                <div class="row">
                  <span>{{ s.label }}</span
                  ><span class="num muted">{{ fmt(s.credits) }}</span>
                </div>
                <div class="bar"><span [style.width.%]="share(s.credits)"></span></div>
              </div>
            }
            <p class="note">
              Tokens da geração no mês: {{ fmt(d.tokens_in) }} de entrada e
              {{ fmt(d.tokens_out) }} de saída. Contas de teste ficam fora.
            </p>
          </section>
        </div>

        <div class="two">
          <section class="panel flush">
            <div class="panel-head">
              <h2>Convites</h2>
              <a class="note" routerLink="/admin/convites">ver todos</a>
            </div>
            <div class="table-box">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Convite</th>
                    <th scope="col" class="num">Contas</th>
                    <th scope="col" class="num">Ativas 7d</th>
                    <th scope="col" class="num">Créditos no mês</th>
                  </tr>
                </thead>
                <tbody>
                  @for (i of d.invites; track i.id) {
                    <tr>
                      <td>
                        {{ i.label }}
                        @if (i.revoked) {
                          <span class="tag muted">REVOGADO</span>
                        }
                      </td>
                      <td class="num">{{ i.people }}</td>
                      <td class="num">{{ i.active }}</td>
                      <td class="num">{{ fmt(i.credits) }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2>Últimos pagamentos</h2>
              <span class="note"
                >Receita líquida no mês: <strong>{{ brl(d.revenue_net_cents) }}</strong></span
              >
            </div>
            @for (p of d.payments; track p.id) {
              <div class="list-line">
                <span class="grow"
                  >{{ p.email }} <span class="muted">· {{ p.label }}</span></span
                >
                <span
                  class="tag"
                  [class.test]="p.environment === 'sandbox'"
                  [class.prod]="p.environment !== 'sandbox'"
                >
                  {{ p.environment === 'sandbox' ? 'SANDBOX' : 'PRODUÇÃO' }}
                </span>
                <span class="tag" [class]="'tag ' + status(p.status).tone">{{
                  status(p.status).label
                }}</span>
                <span class="num" style="width: 80px">{{ brl(p.value_cents) }}</span>
              </div>
            } @empty {
              <p class="note">Nenhum pagamento ainda.</p>
            }
            <a class="btn" routerLink="/admin/pagamentos">Abrir pagamentos</a>
          </section>
        </div>

        <section class="panel">
          <div class="panel-head">
            <h2>Registro de admin</h2>
            <a class="note" routerLink="/admin/registro"
              >Toda ação fica aqui. Não dá para apagar.</a
            >
          </div>
          @for (a of d.audit; track $index) {
            <div class="list-line">
              <span class="mono" style="width: 110px">{{ when(a.at) }}</span>
              <span class="grow">{{ a.actor }}: {{ a.detail }}</span>
            </div>
          } @empty {
            <p class="note">Nada registrado ainda.</p>
          }
        </section>
      </div>
    } @else if (problem()) {
      <p class="problem">{{ problem() }}</p>
    } @else {
      <p class="loading">Carregando…</p>
    }
  `,
  styles: `
    .chart {
      display: flex;
      align-items: flex-end;
      gap: 8px;
      height: 180px;
      border-bottom: 1px solid var(--mn-line);
    }
    .col {
      flex: 1 1 0;
      height: 100%;
      display: flex;
      flex-direction: column;
      justify-content: flex-end;
      align-items: center;
      gap: 6px;
    }
    .col .n {
      font-size: 11px;
      color: var(--mn-text-faint);
      font-variant-numeric: tabular-nums;
    }
    .col .b {
      width: 100%;
      max-width: 28px;
      min-height: 2px;
      border-radius: 6px 6px 0 0;
      background: var(--mn-accent-40);
    }
    .col .b.today {
      background: var(--mn-highlight);
    }
  `,
})
export class AdminOverview {
  private readonly api = inject(AdminApi);
  protected readonly data = signal<Overview | null>(null);
  protected readonly problem = signal<string | null>(null);
  protected readonly days = signal(7);
  protected readonly brl = brl;
  protected readonly when = when;
  protected readonly periods = [
    { days: 1, label: 'Hoje' },
    { days: 7, label: '7 dias' },
    { days: 30, label: '30 dias' },
  ];

  protected readonly bars = computed(() => {
    const days = this.data()?.daily_active ?? [];
    const max = Math.max(1, ...days.map((d) => d.count));
    return days.map((d) => ({ ...d, h: Math.max(1, (d.count / max) * 85) }));
  });
  protected readonly firstDay = computed(() => {
    const first = this.data()?.daily_active[0]?.day;
    return first
      ? new Date(`${first}T12:00:00`)
          .toLocaleDateString('pt-BR', { day: 'numeric', month: 'short' })
          .replace('.', '')
      : '';
  });
  protected readonly chartLabel = computed(
    () =>
      'Contas ativas por dia: ' +
      (this.data()?.daily_active ?? []).map((d) => `${d.day} ${d.count}`).join(', '),
  );

  constructor() {
    void this.load(7);
  }

  protected async load(days: number): Promise<void> {
    this.days.set(days);
    try {
      this.data.set(await this.api.overview(days));
      this.problem.set(null);
    } catch {
      this.problem.set('Não consegui carregar os números agora.');
    }
  }

  protected share(credits: number): number {
    const total = (this.data()?.spend ?? []).reduce((sum, s) => sum + s.credits, 0);
    return total ? (credits / total) * 100 : 0;
  }

  protected fmt(n: number): string {
    return n.toLocaleString('pt-BR');
  }

  protected status(s: string) {
    return STATUS[s] ?? { label: s.toUpperCase(), tone: 'muted' };
  }
}
