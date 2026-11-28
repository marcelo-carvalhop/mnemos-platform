import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { ApiError, Offline } from '../../core/api';
import { Session } from '../../core/session';
import { Sync } from '../../core/sync';

const BRAND = `
  <a class="brand" routerLink="/">
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none">
      <rect x="3" y="6" width="14" height="14" rx="3" stroke="currentColor" stroke-width="1.8" />
      <rect x="7" y="2" width="14" height="14" rx="3" fill="var(--mn-highlight)" />
    </svg>
    Mnemos
  </a>`;

/**
 * Esqueci minha senha (`/esqueci-senha`): pede o link por e-mail.
 *
 * A resposta é a mesma para qualquer endereço — dizer "não existe conta com
 * esse e-mail" transformaria o formulário num verificador de cadastros.
 */
@Component({
  selector: 'app-forgot-password',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, RouterLink],
  styleUrl: './password.css',
  template: `
    <div class="wrap">
      ${BRAND}
      <form class="card" (submit)="send($event)">
        <p class="kicker">Sua conta</p>
        <h1>Esqueci minha senha</h1>
        <p>Digite o e-mail da sua conta. Mandamos um link para você criar uma senha nova.</p>
        <label>
          <span>E-mail</span>
          <input
            type="email"
            name="email"
            autocomplete="email"
            required
            [(ngModel)]="email"
            [disabled]="busy()"
          />
        </label>
        @if (sent(); as address) {
          <p class="notice" role="status">
            Se existir uma conta com <strong>{{ address }}</strong
            >, o link chega em instantes. Olhe também o spam. O link vale por 1 hora.
          </p>
        }
        @if (problem(); as message) {
          <p class="problem" role="alert">{{ message }}</p>
        }
        <button class="primary" type="submit" [disabled]="busy() || !email().includes('@')">
          {{ busy() ? 'Um momento…' : sent() ? 'Mandar de novo' : 'Mandar o link' }}
        </button>
        <a class="back" routerLink="/entrar">Voltar para entrar</a>
      </form>
    </div>
  `,
})
export class ForgotPassword {
  private readonly session = inject(Session);

  protected readonly email = signal('');
  protected readonly busy = signal(false);
  protected readonly sent = signal<string | null>(null);
  protected readonly problem = signal<string | null>(null);

  constructor() {
    const fromQuery = inject(ActivatedRoute).snapshot.queryParamMap.get('email');
    if (fromQuery) this.email.set(fromQuery);
  }

  protected async send(event: Event): Promise<void> {
    event.preventDefault();
    const email = this.email().trim();
    if (!email.includes('@') || this.busy()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      await this.session.forgotPassword(email);
      this.sent.set(email);
    } catch (e) {
      this.problem.set(
        e instanceof Offline
          ? 'Sem conexão com o servidor. Tente de novo.'
          : 'Não consegui mandar agora. Tente em um minuto.',
      );
    } finally {
      this.busy.set(false);
    }
  }
}

/**
 * Criar senha nova (`/redefinir-senha?token=…`): o link do e-mail cai aqui.
 * Trocar a senha já entra na conta neste navegador e encerra as outras sessões.
 */
@Component({
  selector: 'app-reset-password',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, RouterLink],
  styleUrl: './password.css',
  template: `
    <div class="wrap">
      ${BRAND}
      <form class="card" (submit)="save($event)">
        <p class="kicker">Sua conta</p>
        <h1>Criar senha nova</h1>
        <p>Depois disso você entra direto, e os outros aparelhos vão pedir a senha nova.</p>
        <label>
          <span>Senha nova</span>
          <input
            type="password"
            name="password"
            autocomplete="new-password"
            minlength="8"
            required
            [(ngModel)]="password"
            [disabled]="busy()"
          />
          <small>Ao menos 8 caracteres.</small>
        </label>
        <label>
          <span>Repita a senha</span>
          <input
            type="password"
            name="confirm"
            autocomplete="new-password"
            required
            [(ngModel)]="confirm"
            [disabled]="busy()"
          />
        </label>
        @if (problem(); as message) {
          <p class="problem" role="alert">{{ message }}</p>
        }
        <button class="primary" type="submit" [disabled]="busy() || !valid()">
          {{ busy() ? 'Um momento…' : 'Salvar e entrar' }}
        </button>
        <a class="back" routerLink="/esqueci-senha">Pedir outro link</a>
      </form>
    </div>
  `,
})
export class ResetPassword {
  private readonly session = inject(Session);
  private readonly sync = inject(Sync);
  private readonly router = inject(Router);
  private readonly token = inject(ActivatedRoute).snapshot.queryParamMap.get('token') ?? '';

  protected readonly password = signal('');
  protected readonly confirm = signal('');
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(
    this.token ? null : 'Este link está incompleto. Peça um novo.',
  );
  protected readonly valid = computed(
    () =>
      this.token.length > 0 && this.password().length >= 8 && this.password() === this.confirm(),
  );

  protected async save(event: Event): Promise<void> {
    event.preventDefault();
    if (this.password() !== this.confirm()) {
      this.problem.set('As duas senhas não são iguais.');
      return;
    }
    if (!this.valid() || this.busy()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      await this.session.resetPassword(this.token, this.password());
      await this.sync.syncNow();
      await this.router.navigate(['/hoje']);
    } catch (e) {
      this.busy.set(false);
      if (e instanceof Offline) this.problem.set('Sem conexão com o servidor. Tente de novo.');
      else if (e instanceof ApiError && e.status === 400)
        this.problem.set('Este link já foi usado ou expirou. Peça um novo.');
      else this.problem.set('Não consegui salvar agora. Tente de novo.');
    }
  }
}
