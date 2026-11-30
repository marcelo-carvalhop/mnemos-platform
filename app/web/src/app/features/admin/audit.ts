import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { AdminApi, when, type AuditLine } from './admin-api';

const ACTIONS: Record<string, { label: string; tone: string }> = {
  test_on: { label: 'CONTA DE TESTE', tone: 'test' },
  test_off: { label: 'VOLTOU PARA PRODUÇÃO', tone: 'prod' },
  invite_create: { label: 'CONVITE CRIADO', tone: 'info' },
  invite_revoke: { label: 'CONVITE REVOGADO', tone: 'info' },
  coupon_create: { label: 'CUPOM CRIADO', tone: 'info' },
  coupon_update: { label: 'CUPOM ALTERADO', tone: 'info' },
  credits_adjust: { label: 'CRÉDITOS', tone: 'neutral' },
  login: { label: 'ENTROU', tone: 'ok' },
  logout: { label: 'SAIU', tone: 'muted' },
  denied: { label: 'ACESSO NEGADO', tone: 'dark' },
  code_failed: { label: 'CÓDIGO ERRADO', tone: 'warn' },
};

@Component({
  selector: 'app-admin-audit',
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './admin.css',
  template: `
    <header class="head">
      <div>
        <span class="eyebrow">Só leitura</span>
        <h1>Registro de admin</h1>
        <p class="lede">
          Tudo o que um admin faz fica aqui, com quem, quando e de onde. As tentativas de abrir o
          admin sem permissão também. Ninguém consegue editar ou apagar uma linha, nem pelo painel:
          o próprio banco recusa.
        </p>
      </div>
    </header>

    <div class="stack">
      @if (denied() > 0 && type() !== 'denied') {
        <div
          class="banner"
          role="status"
          style="display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between"
        >
          <span
            ><strong
              >{{ denied() }} {{ denied() === 1 ? 'tentativa' : 'tentativas' }} de acesso
              {{ denied() === 1 ? 'negada' : 'negadas' }}</strong
            >
            nas últimas 24 horas.</span
          >
          <button type="button" class="btn danger-ghost" (click)="load('denied')">
            Ver tentativas
          </button>
        </div>
      }

      <div class="pills" role="group" aria-label="Tipo de ação">
        @for (f of filters; track f.id) {
          <button type="button" class="pill" [class.on]="type() === f.id" (click)="load(f.id)">
            {{ f.label }}<small>{{ counts()[f.id] ?? 0 }}</small>
          </button>
        }
      </div>

      <div class="panel flush">
        <div class="table-box">
          <table style="min-width: 900px">
            <thead>
              <tr>
                <th scope="col">Quando</th>
                <th scope="col">Quem</th>
                <th scope="col">Ação</th>
                <th scope="col">Detalhe</th>
                <th scope="col">De onde</th>
              </tr>
            </thead>
            <tbody>
              @for (l of lines(); track $index) {
                <tr>
                  <td class="mono" style="white-space: nowrap">{{ when(l.at) }}</td>
                  <td style="white-space: nowrap">{{ l.actor }}</td>
                  <td>
                    <span [class]="'tag ' + action(l.action).tone">{{
                      action(l.action).label
                    }}</span>
                  </td>
                  <td class="muted">
                    {{ l.detail }}
                    @if (l.target) {
                      <span class="note"> · {{ l.target }}</span>
                    }
                  </td>
                  <td class="note" style="white-space: nowrap" [title]="l.user_agent">
                    {{ l.ip || '—' }} · {{ browser(l.user_agent) }}
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="5" class="muted">Nada registrado neste filtro.</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
      <p class="note">
        Mostrando os últimos 30 dias. O registro inteiro fica no banco e entra no backup.
      </p>
    </div>
  `,
})
export class AdminAudit {
  private readonly api = inject(AdminApi);
  protected readonly lines = signal<AuditLine[]>([]);
  protected readonly counts = signal<Record<string, number>>({});
  protected readonly denied = signal(0);
  protected readonly type = signal('all');
  protected readonly when = when;
  protected readonly filters = [
    { id: 'all', label: 'Tudo' },
    { id: 'test', label: 'Contas de teste' },
    { id: 'invite', label: 'Convites' },
    { id: 'credits', label: 'Créditos' },
    { id: 'coupon', label: 'Cupons' },
    { id: 'login', label: 'Entradas' },
    { id: 'denied', label: 'Acessos negados' },
  ];

  constructor() {
    void this.load('all');
  }

  protected async load(type: string): Promise<void> {
    this.type.set(type);
    const page = await this.api.audit(type);
    this.lines.set(page.lines);
    this.counts.set(page.counts);
    this.denied.set(page.denied_24h);
  }

  protected action(a: string) {
    return ACTIONS[a] ?? { label: a.toUpperCase(), tone: 'muted' };
  }

  protected browser(ua: string): string {
    if (!ua) return '—';
    if (/Edg\//.test(ua)) return 'Edge';
    if (/Chrome\//.test(ua)) return 'Chrome';
    if (/Firefox\//.test(ua)) return 'Firefox';
    if (/Safari\//.test(ua)) return 'Safari';
    if (/python|curl|httpx|Go-http/i.test(ua)) return 'script';
    return 'outro';
  }
}
