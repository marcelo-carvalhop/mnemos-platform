import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { AdminApi, adminProblem } from './admin-api';

/**
 * A moldura do admin. Três estados: verificando; porta fechada (pede o código
 * do autenticador); aberta. Quem não é admin recebe 404 do servidor e volta
 * para Hoje sem ver nada daqui.
 */
@Component({
  selector: 'app-admin-shell',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterOutlet, RouterLink, RouterLinkActive, FormsModule],
  styleUrls: ['./admin.css', './admin-shell.css'],
  template: `
    @switch (api.state()) {
      @case ('open') {
        <div class="frame">
          <nav class="side" aria-label="Admin">
            <a class="brand" routerLink="/admin">
              <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none">
                <rect
                  x="3"
                  y="6"
                  width="14"
                  height="14"
                  rx="3"
                  stroke="currentColor"
                  stroke-width="1.8"
                />
                <rect x="7" y="2" width="14" height="14" rx="3" fill="#6f95d6" />
              </svg>
              <span>Mnemos</span>
              <span class="badge">ADMIN</span>
            </a>
            <div class="links">
              @for (link of links; track link.path) {
                <a
                  [routerLink]="link.path"
                  routerLinkActive="on"
                  [routerLinkActiveOptions]="{ exact: link.exact }"
                  >{{ link.label }}</a
                >
              }
            </div>
            <div class="me">
              <span class="eyebrow-dark">Sessão de admin</span>
              <span class="mail">{{ api.email() }}</span>
              <span>Ações sensíveis pedem o código do autenticador.</span>
              <div class="me-actions">
                <a routerLink="/hoje">Voltar ao app</a>
                <button type="button" (click)="leave()">Sair do admin</button>
              </div>
            </div>
          </nav>
          <main class="content">
            <router-outlet />
          </main>
        </div>
      }
      @case ('locked') {
        <div class="door">
          <form class="panel" (submit)="enter($event)">
            <p class="eyebrow">Mnemos · admin</p>
            <h1>Código do autenticador</h1>
            <p class="lede">
              Abra o aplicativo autenticador e digite os 6 dígitos de "Mnemos Admin".
            </p>
            <label class="field">
              <span class="sr">Código</span>
              <input
                class="code"
                name="code"
                inputmode="numeric"
                autocomplete="one-time-code"
                maxlength="6"
                placeholder="000000"
                [ngModel]="code()"
                (ngModelChange)="code.set(digits($event))"
                [disabled]="busy()"
              />
            </label>
            @if (problem(); as p) {
              <p class="problem" role="alert">{{ p }}</p>
            }
            <button class="btn primary" type="submit" [disabled]="busy() || code().length !== 6">
              {{ busy() ? 'Conferindo…' : 'Entrar' }}
            </button>
            <a class="btn" routerLink="/hoje">Voltar ao app</a>
          </form>
        </div>
      }
      @default {
        <p class="loading door">Carregando…</p>
      }
    }
  `,
})
export class AdminShell {
  protected readonly api = inject(AdminApi);
  private readonly router = inject(Router);
  protected readonly code = signal('');
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);

  protected readonly links = [
    { path: '/admin', label: 'Visão geral', exact: true },
    { path: '/admin/contas', label: 'Contas', exact: false },
    { path: '/admin/pagamentos', label: 'Pagamentos', exact: false },
    { path: '/admin/convites', label: 'Convites', exact: false },
    { path: '/admin/cupons', label: 'Cupons', exact: false },
    { path: '/admin/registro', label: 'Registro de admin', exact: false },
  ];

  constructor() {
    void this.start();
  }

  private async start(): Promise<void> {
    await this.api.check();
    if (this.api.state() === 'denied') void this.router.navigate(['/hoje'], { replaceUrl: true });
  }

  protected digits(value: string): string {
    return (value ?? '').replace(/\D/g, '').slice(0, 6);
  }

  protected async enter(event: Event): Promise<void> {
    event.preventDefault();
    if (this.code().length !== 6 || this.busy()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      await this.api.enter(this.code());
      this.code.set('');
    } catch (e) {
      this.problem.set(adminProblem(e));
    } finally {
      this.busy.set(false);
    }
  }

  protected async leave(): Promise<void> {
    await this.api.leave();
  }
}
