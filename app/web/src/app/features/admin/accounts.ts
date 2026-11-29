import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { AdminApi, ago, type AccountRow } from './admin-api';

@Component({
  selector: 'app-admin-accounts',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, FormsModule],
  styleUrl: './admin.css',
  template: `
    <header class="head">
      <div>
        <span class="eyebrow">{{ counts()['all'] ?? 0 }} contas</span>
        <h1>Contas</h1>
      </div>
    </header>

    <div class="stack">
      <div class="pills" style="align-items: center">
        <label class="sr" for="q">Buscar conta</label>
        <input
          id="q"
          class="search"
          type="search"
          placeholder="Buscar por e-mail ou convite"
          [ngModel]="q()"
          (ngModelChange)="search($event)"
        />
        <div class="pills" role="group" aria-label="Filtro">
          @for (f of filters; track f.id) {
            <button type="button" class="pill" [class.on]="filter() === f.id" (click)="pick(f.id)">
              {{ f.label }}<small>{{ counts()[f.id] ?? 0 }}</small>
            </button>
          }
        </div>
      </div>

      <div class="panel flush">
        <div class="table-box">
          <table style="min-width: 960px">
            <thead>
              <tr>
                <th scope="col">Conta</th>
                <th scope="col">Convite</th>
                <th scope="col">Plano</th>
                <th scope="col">Créditos no mês</th>
                <th scope="col" class="num">Revisões 7d</th>
                <th scope="col">Última vez</th>
                <th scope="col">Pagamentos</th>
                <th scope="col"><span class="sr">Abrir</span></th>
              </tr>
            </thead>
            <tbody>
              @for (r of rows(); track r.id) {
                <tr>
                  <td>
                    <span class="who"
                      ><span>{{ r.email }}</span
                      ><small>criada {{ ago(r.created_at) }}</small></span
                    >
                  </td>
                  <td class="muted">{{ r.invite }}</td>
                  <td>{{ r.plan }}</td>
                  <td>
                    <span class="pills" style="align-items: center; gap: 10px">
                      <span class="bar small"
                        ><span
                          [style.width.%]="
                            r.credits_total ? (r.credits_used / r.credits_total) * 100 : 0
                          "
                        ></span
                      ></span>
                      <span class="num muted">{{ r.credits_used }} / {{ r.credits_total }}</span>
                    </span>
                  </td>
                  <td class="num">{{ r.reviews_7d }}</td>
                  <td class="muted">{{ ago(r.last_active) }}</td>
                  <td>
                    @if (r.test) {
                      <span class="tag test">SANDBOX · TESTE</span>
                    } @else {
                      <span class="tag prod">PRODUÇÃO</span>
                    }
                  </td>
                  <td style="text-align: right">
                    <a class="btn" [routerLink]="['/admin/contas', r.id]">Abrir</a>
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="8" class="muted">
                    {{ loading() ? 'Carregando…' : 'Nenhuma conta.' }}
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
      <p class="note">
        Contas de teste pagam no sandbox do Asaas e ficam fora da receita e dos números de uso.
      </p>
    </div>
  `,
})
export class AdminAccounts {
  private readonly api = inject(AdminApi);
  protected readonly rows = signal<AccountRow[]>([]);
  protected readonly counts = signal<Record<string, number>>({});
  protected readonly q = signal('');
  protected readonly filter = signal('all');
  protected readonly loading = signal(true);
  protected readonly ago = ago;
  protected readonly filters = [
    { id: 'all', label: 'Todas' },
    { id: 'free', label: 'Grátis' },
    { id: 'courtesy', label: 'Cortesia' },
    { id: 'paid', label: 'Pagantes' },
    { id: 'test', label: 'Teste' },
  ];
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor() {
    void this.load();
  }

  protected search(value: string): void {
    this.q.set(value);
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.load(), 250);
  }

  protected pick(id: string): void {
    this.filter.set(id);
    void this.load();
  }

  private async load(): Promise<void> {
    this.loading.set(true);
    try {
      const data = await this.api.accounts(this.q(), this.filter());
      this.rows.set(data.rows);
      this.counts.set(data.counts);
    } finally {
      this.loading.set(false);
    }
  }
}
