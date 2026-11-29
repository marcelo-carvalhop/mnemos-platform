import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AdminApi, STATUS, brl, when, type PaymentLine, type PaymentsPage } from './admin-api';

interface Step {
  what: string;
  at: string;
  done: boolean;
}

@Component({
  selector: 'app-admin-payments',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  styleUrl: './admin.css',
  template: `
    <header class="head">
      <div>
        <span class="eyebrow">Asaas · este mês</span>
        <h1>Pagamentos</h1>
      </div>
      <div class="segment" role="group" aria-label="Ambiente">
        <button type="button" [class.on]="env() === 'production'" (click)="setEnv('production')">
          Produção
        </button>
        <button
          type="button"
          class="sandbox"
          [class.on]="env() === 'sandbox'"
          (click)="setEnv('sandbox')"
        >
          Sandbox
        </button>
      </div>
    </header>

    @if (data(); as d) {
      <div class="stack">
        @if (env() === 'sandbox') {
          <p class="banner" role="status">
            Você está vendo o <strong>sandbox</strong>: compras das contas de teste. Nenhum desses
            valores é dinheiro de verdade, e nada aqui entra na receita.
          </p>
        }

        <section class="kpis" aria-label="Resumo">
          <div class="kpi">
            <span class="label">{{
              env() === 'sandbox' ? 'Valor simulado (líquido)' : 'Receita líquida no mês'
            }}</span>
            <span class="value">{{ brl(d.revenue_net_cents) }}</span>
            <span class="sub">{{ brl(d.revenue_gross_cents) }} bruto</span>
          </div>
          <div class="kpi">
            <span class="label">Assinantes do plano</span>
            <span class="value">{{ d.subscribers }}</span>
            <span class="sub">+{{ d.one_month }} que pagaram 1 mês avulso</span>
          </div>
          <div class="kpi">
            <span class="label">Pacotes vendidos</span>
            <span class="value">{{ d.packs_sold }}</span>
            <span class="sub">+{{ fmt(d.pack_credits) }} créditos</span>
          </div>
          <div class="kpi">
            <span class="label">Aguardando pagamento</span>
            <span class="value">{{ d.pending_count }}</span>
            <span class="sub">{{ brl(d.pending_cents) }} nas últimas 2 horas</span>
          </div>
          <div class="kpi">
            <span class="label">Reembolsos</span>
            <span class="value">{{ d.refunds_count }}</span>
            <span class="sub">{{ brl(d.refunds_cents) }}</span>
          </div>
        </section>

        <div class="two">
          <section class="panel">
            <div class="panel-head">
              <h2>De onde vem o dinheiro</h2>
              <span class="note">líquido, depois da taxa do Asaas</span>
            </div>
            @for (m of d.mix; track m.product) {
              <div class="stack" style="gap: 6px">
                <div class="row">
                  <span
                    >{{ m.label }} <span class="muted">· {{ m.count }}</span></span
                  ><span class="num">{{ brl(m.net_cents) }}</span>
                </div>
                <div class="bar"><span [style.width.%]="mixShare(m.net_cents)"></span></div>
              </div>
            }
          </section>

          <section class="panel" [style.border-color]="hookAlert() ? 'var(--mn-terracotta)' : null">
            <h2>Avisos do Asaas</h2>
            <div class="row" style="justify-content: flex-start; align-items: center">
              <span
                aria-hidden="true"
                class="dot"
                [style.background]="hookAlert() ? 'var(--mn-again)' : 'var(--mn-sage)'"
              ></span>
              <span>{{ hookText() }}</span>
            </div>
            <dl class="facts">
              <div>
                <dt>Recebidos no mês</dt>
                <dd>{{ d.webhooks_month }}</dd>
              </div>
              <div>
                <dt>Último aviso</dt>
                <dd>{{ when(d.webhook_last) }}</dd>
              </div>
            </dl>
            <p class="note">
              Se a fila de avisos parar, quem paga fica sem crédito até ela voltar. Reative no
              painel do Asaas (Integrações › Webhooks) e os avisos atrasados chegam sozinhos.
            </p>
          </section>
        </div>

        <section class="purchases" aria-labelledby="compras">
          <div class="panel flush grow">
            <div class="panel-head">
              <h2 id="compras">Compras</h2>
              <div class="pills" role="group" aria-label="Situação">
                @for (f of statusFilters; track f.id) {
                  <button
                    type="button"
                    class="pill"
                    [class.on]="status() === f.id"
                    (click)="setStatus(f.id)"
                  >
                    {{ f.label }}
                  </button>
                }
              </div>
            </div>
            <div class="table-box">
              <table style="min-width: 760px">
                <thead>
                  <tr>
                    <th scope="col">Quando</th>
                    <th scope="col">Conta</th>
                    <th scope="col">Produto</th>
                    <th scope="col">Forma</th>
                    <th scope="col">Situação</th>
                    <th scope="col" class="num">Valor</th>
                  </tr>
                </thead>
                <tbody>
                  @for (r of d.rows; track r.id) {
                    <tr [class.selected]="selected()?.id === r.id">
                      <td class="mono">{{ when(r.at) }}</td>
                      <td>
                        <button type="button" class="linklike" (click)="pick(r)">
                          {{ r.email }}
                        </button>
                      </td>
                      <td>{{ r.label }}</td>
                      <td class="muted">{{ r.method ?? '—' }}</td>
                      <td>
                        <span [class]="'tag ' + st(r.status).tone">{{ st(r.status).label }}</span>
                      </td>
                      <td class="num">{{ brl(r.value_cents) }}</td>
                    </tr>
                  } @empty {
                    <tr>
                      <td colspan="6" class="muted">Nenhuma compra nessa situação.</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          </div>

          <aside class="panel detail" aria-label="Detalhe da compra">
            @if (selected(); as s) {
              <div class="stack" style="gap: 4px">
                <span class="eyebrow">Compra selecionada</span>
                <h2 style="font-size: 19px">{{ s.label }} · {{ brl(s.value_cents) }}</h2>
                <span class="muted"
                  >{{ s.email }} · {{ s.method ?? 'forma ainda não informada' }}</span
                >
              </div>
              <ol class="steps">
                @for (step of steps(); track $index) {
                  <li [class.done]="step.done">
                    <span class="dot" aria-hidden="true"></span>
                    <span class="stack" style="gap: 2px">
                      <span>{{ step.what }}</span>
                      <span class="mono">{{ step.at }}</span>
                    </span>
                  </li>
                }
              </ol>
              <dl class="facts">
                <div>
                  <dt>Créditos</dt>
                  <dd>{{ creditsText(s) }}</dd>
                </div>
                <div>
                  <dt>Líquido</dt>
                  <dd>{{ s.net_cents !== null ? brl(s.net_cents) : '—' }}</dd>
                </div>
                <div>
                  <dt>Ambiente</dt>
                  <dd>{{ s.environment === 'sandbox' ? 'Sandbox (teste)' : 'Produção' }}</dd>
                </div>
                <div>
                  <dt>Código no Asaas</dt>
                  <dd class="mono">{{ s.provider_ref ?? '—' }}</dd>
                </div>
              </dl>
              <div class="actions">
                <a class="btn" [href]="asaasUrl()" target="_blank" rel="noopener">Abrir o Asaas</a>
                <a class="btn" [routerLink]="['/admin/contas', s.user_id]">Ver a conta</a>
              </div>
              <p class="note">{{ hint(s.status) }}</p>
            } @else {
              <p class="note">
                Escolha uma compra para ver o caminho dela, do checkout aos créditos.
              </p>
            }
          </aside>
        </section>

        <section class="panel flush">
          <div class="panel-head">
            <h2>Assinaturas</h2>
            <span class="note">o cartão é cobrado todo mês pelo Asaas</span>
          </div>
          <div class="table-box">
            <table style="min-width: 640px">
              <thead>
                <tr>
                  <th scope="col">Conta</th>
                  <th scope="col">Tipo</th>
                  <th scope="col">Desde</th>
                  <th scope="col">Plano vale até</th>
                  <th scope="col">Situação</th>
                </tr>
              </thead>
              <tbody>
                @for (s of d.subscriptions; track s.user_id + s.product) {
                  <tr>
                    <td>
                      <a [routerLink]="['/admin/contas', s.user_id]">{{ s.email }}</a>
                    </td>
                    <td class="muted">
                      {{ subLabel(s.product) }}
                    </td>
                    <td class="muted">{{ day(s.since) }}</td>
                    <td class="muted">{{ day(s.until) }}</td>
                    <td>
                      @if (s.active) {
                        <span class="tag ok">{{
                          s.product.endsWith('_month') ? '1 MÊS' : 'EM DIA'
                        }}</span>
                      } @else {
                        <span class="tag warn">VENCIDO</span>
                      }
                    </td>
                  </tr>
                } @empty {
                  <tr>
                    <td colspan="5" class="muted">Ninguém assinou ainda.</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </section>
      </div>
    } @else {
      <p class="loading">Carregando…</p>
    }
  `,
  styles: `
    .purchases {
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      align-items: flex-start;
    }
    .grow {
      flex: 999 1 560px;
    }
    .detail {
      flex: 1 1 320px;
    }
    .dot {
      display: inline-block;
      width: 10px;
      height: 10px;
      border-radius: 999px;
      flex: none;
    }
    .steps {
      margin: 0;
      padding: 0;
      list-style: none;
      display: flex;
      flex-direction: column;
      gap: 14px;
      font-size: 14px;
    }
    .steps li {
      display: flex;
      gap: 12px;
      align-items: flex-start;
      color: var(--mn-text-faint);
    }
    .steps li .dot {
      margin-top: 5px;
      background: var(--mn-accent-40);
    }
    .steps li.done {
      color: var(--mn-text);
    }
    .steps li.done .dot {
      background: var(--mn-good);
    }
  `,
})
export class AdminPayments {
  private readonly api = inject(AdminApi);
  protected readonly data = signal<PaymentsPage | null>(null);
  protected readonly env = signal<'production' | 'sandbox'>('production');
  protected readonly status = signal('all');
  protected readonly selected = signal<PaymentLine | null>(null);
  protected readonly brl = brl;
  protected readonly when = when;
  protected readonly statusFilters = [
    { id: 'all', label: 'Todas' },
    { id: 'paid', label: 'Pagas' },
    { id: 'pending', label: 'Aguardando' },
    { id: 'expired', label: 'Expiradas' },
    { id: 'refunded', label: 'Reembolsadas' },
  ];

  protected readonly hookAlert = computed(() => this.data()?.webhook_queue === 'interrupted');
  protected readonly hookText = computed(() => {
    const d = this.data();
    if (!d) return '';
    if (d.webhook_queue === 'interrupted')
      return 'A fila de avisos está parada no Asaas. Compras pagas não estão liberando créditos.';
    if (d.webhook_queue === 'unknown')
      return (
        'Não deu para consultar o Asaas agora. ' +
        (d.webhook_last ? `Último aviso ${when(d.webhook_last)}.` : '')
      );
    return d.webhook_last
      ? `Chegando normalmente. Último aviso ${when(d.webhook_last)}.`
      : 'Fila ativa. Nenhum aviso recebido ainda.';
  });
  protected readonly asaasUrl = computed(() =>
    this.env() === 'sandbox' ? 'https://sandbox.asaas.com' : 'https://www.asaas.com',
  );
  protected readonly steps = computed<Step[]>(() => {
    const s = this.selected();
    if (!s) return [];
    const opened = { what: 'Checkout aberto na Carteira', at: when(s.at), done: true };
    if (s.status === 'paid') {
      return [
        s.label.includes('renovação')
          ? { what: 'Cobrança mensal da assinatura', at: when(s.at), done: true }
          : opened,
        { what: 'Asaas confirmou o pagamento e avisou', at: when(s.paid_at), done: true },
        {
          what: s.credits
            ? `${s.credits} créditos liberados`
            : s.product.startsWith('essential')
              ? 'Plano Essencial liberado'
              : 'Plano com IA liberado',
          at: when(s.paid_at),
          done: true,
        },
      ];
    }
    if (s.status === 'pending') {
      return [
        opened,
        { what: 'Esperando o pagamento no Asaas', at: 'expira 1 hora depois', done: false },
        { what: 'Créditos só entram quando o Asaas avisar', at: '', done: false },
      ];
    }
    if (s.status === 'refunded') {
      return [
        opened,
        { what: 'Pago e liberado', at: when(s.paid_at), done: true },
        {
          what: 'Reembolsado no Asaas; o que a compra deu foi retirado',
          at: when(s.refunded_at),
          done: true,
        },
      ];
    }
    return [
      opened,
      {
        what:
          s.status === 'canceled'
            ? 'A pessoa cancelou na página do Asaas'
            : 'Ninguém pagou em 1 hora: expirou',
        at: '',
        done: false,
      },
    ];
  });

  constructor() {
    void this.load();
  }

  protected setEnv(env: 'production' | 'sandbox'): void {
    this.env.set(env);
    this.status.set('all');
    void this.load();
  }

  protected setStatus(status: string): void {
    this.status.set(status);
    void this.load();
  }

  protected pick(row: PaymentLine): void {
    this.selected.set(row);
  }

  private async load(): Promise<void> {
    const data = await this.api.payments(this.env(), this.status());
    this.data.set(data);
    const current = this.selected();
    this.selected.set(data.rows.find((r) => r.id === current?.id) ?? data.rows[0] ?? null);
  }

  protected mixShare(cents: number): number {
    const total = (this.data()?.mix ?? []).reduce((sum, m) => sum + m.net_cents, 0);
    return total ? (cents / total) * 100 : 0;
  }

  protected st(s: string) {
    return STATUS[s] ?? { label: s.toUpperCase(), tone: 'muted' };
  }

  protected fmt(n: number): string {
    return n.toLocaleString('pt-BR');
  }

  protected day(at: string | null): string {
    return at ? new Date(at).toLocaleDateString('pt-BR') : '—';
  }

  protected subLabel(product: string): string {
    const plan = product.startsWith('essential') ? 'Essencial' : 'Com IA';
    return product.endsWith('_month') ? `${plan}, 1 mês avulso` : `${plan}, mensal no cartão`;
  }

  protected creditsText(s: PaymentLine): string {
    if (s.status === 'refunded') return s.credits ? `${s.credits} retirados` : 'plano encerrado';
    if (s.status !== 'paid') return 'ainda não';
    return s.credits
      ? `+${s.credits}`
      : s.product.startsWith('essential')
        ? 'plano Essencial'
        : 'plano com IA';
  }

  protected hint(status: string): string {
    if (status === 'paid')
      return 'Reembolso é feito no painel do Asaas. Quando ele avisar, o que a compra deu sai da conta sozinho.';
    if (status === 'pending')
      return 'Se a pessoa disser que pagou e nada entrou, confira "Avisos do Asaas" antes de qualquer ajuste manual.';
    if (status === 'refunded')
      return 'O dinheiro voltou para a pessoa e os créditos daquela compra foram retirados.';
    return 'Nada foi cobrado. A pessoa pode abrir outra compra na Carteira.';
  }
}
