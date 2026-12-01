import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { ApiError, Offline } from '../../core/api';
import { Credits, brl } from '../../core/credits';
import { Session } from '../../core/session';
import { Sync } from '../../core/sync';

/**
 * Entrar ou criar conta — a outra tela que o aplicativo não tem.
 *
 * Num servidor só para convidados, criar conta pede o código de convite e
 * termina num e-mail de confirmação: a sessão nasce quando a pessoa abre o
 * link (`/confirmar`), não aqui. Num servidor aberto, entra direto. Um formulário só, com um botão que muda de papel, porque
 * "entrar" e "criar conta" são a mesma intenção — usar o produto — e duas
 * páginas separadas obrigam a escolher antes de saber qual é o seu caso.
 */
const CHOSEN: Record<string, { name: string; price: string }> = {
  essencial: { name: 'Essencial', price: 'R$ 19,90/mês' },
  ia: { name: 'Com IA', price: 'R$ 39,90/mês' },
};

@Component({
  selector: 'app-sign-in',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, RouterLink],
  styleUrl: './sign-in.css',
  template: `
    <aside class="pitch">
      <a class="brand" routerLink="/">
        <svg class="mark" aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none">
          <rect
            x="3"
            y="6"
            width="14"
            height="14"
            rx="3"
            stroke="currentColor"
            stroke-width="1.8"
          />
          <rect x="7" y="2" width="14" height="14" rx="3" fill="var(--mn-highlight)" />
        </svg>
        Mnemos
      </a>

      <div class="pitch-body">
        <p class="claim">
          O que você aprendeu,<br /><span class="quiet">de volta na hora certa.</span>
        </p>
        <ul class="perks">
          <li>Grátis para começar, sem cartão</li>
          <li>A IA escreve os cards, você aprova cada um</li>
          <li>No computador e no celular, com o mesmo histórico</li>
        </ul>
      </div>
    </aside>

    <main class="panel">
      @if (sentTo(); as address) {
        <form class="sent" (submit)="confirmCode($event)" aria-live="polite">
          <h1>Confirme seu e-mail</h1>
          <p class="lede">
            Mandamos um código de 6 dígitos para <strong>{{ address }}</strong
            >. Digite-o aqui para ativar a conta.
          </p>

          <div class="box">
            <label>
              <span>Código</span>
              <input
                class="code"
                type="text"
                name="code"
                inputmode="numeric"
                autocomplete="one-time-code"
                maxlength="7"
                placeholder="000000"
                required
                [(ngModel)]="code"
                [disabled]="busy()"
              />
            </label>

            @if (problem(); as message) {
              <p class="problem" role="alert">{{ message }}</p>
            }
            @if (notice(); as message) {
              <p class="notice" role="status">{{ message }}</p>
            }

            <button class="primary" type="submit" [disabled]="!codeReady() || busy()">
              {{ busy() ? 'Um momento…' : 'Confirmar e entrar' }}
            </button>

            <div class="invite-row">
              <span>Não chegou? Olhe o spam.</span>
              <button type="button" class="link" (click)="resend()" [disabled]="busy()">
                Mandar outro código
              </button>
            </div>
          </div>

          <p class="switch">
            E-mail errado?
            <button type="button" (click)="backToSignIn()">Trocar</button>
          </p>
        </form>
      } @else {
        <form (submit)="submit($event)">
          <h1>{{ creating() ? 'Criar sua conta' : 'Entrar' }}</h1>
          <p class="lede">
            {{
              creating()
                ? inviteRequired()
                  ? 'Use o código de convite que você recebeu.'
                  : googleOnly()
                    ? 'Um clique com sua conta Google, sem senha nova.'
                    : 'Estude no computador e no celular com o mesmo histórico.'
                : 'Continue de onde parou, em qualquer aparelho.'
            }}
          </p>

          @if (chosen(); as plan) {
            <p class="chosen">
              <span
                >Plano escolhido: <strong>{{ plan.name }}</strong> · {{ chosenPrice() }}</span
              >
              <span class="chosen-next">{{
                creating()
                  ? 'Depois de criar a conta, é só pagar.'
                  : 'Depois de entrar, é só pagar.'
              }}</span>
            </p>
          }

          <div class="box">
            @if (creating() && inviteRequired()) {
              <label>
                <span>Código de convite</span>
                <input
                  type="text"
                  name="invite"
                  autocomplete="off"
                  autocapitalize="none"
                  spellcheck="false"
                  required
                  [(ngModel)]="invite"
                  [disabled]="busy()"
                />
              </label>
            }

            @if (googleClientId()) {
              <div class="google-slot" #googleButton aria-label="Continuar com Google"></div>
              @if (!googleOnly()) {
                <p class="or"><span>ou com e-mail</span></p>
              }
            }

            @if (!googleOnly()) {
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

              <label>
                <span>Senha</span>
                <input
                  type="password"
                  name="password"
                  [attr.autocomplete]="creating() ? 'new-password' : 'current-password'"
                  required
                  minlength="8"
                  [(ngModel)]="password"
                  [disabled]="busy()"
                />
                @if (creating()) {
                  <small>Ao menos 8 caracteres.</small>
                } @else {
                  <a
                    class="forgot"
                    routerLink="/esqueci-senha"
                    [queryParams]="email().includes('@') ? { email: email().trim() } : {}"
                    >Esqueci minha senha</a
                  >
                }
              </label>
            }

            @if (problem(); as message) {
              <p class="problem" role="alert">
                {{ message }}
                @if (unconfirmed()) {
                  <button type="button" class="inline" (click)="resend()" [disabled]="busy()">
                    Mandar um código
                  </button>
                }
              </p>
            }
            @if (notice(); as message) {
              <p class="notice" role="status">{{ message }}</p>
            }

            @if (!googleOnly()) {
              <button class="primary" type="submit" [disabled]="!valid() || busy()">
                {{ busy() ? 'Um momento…' : creating() ? 'Criar conta' : 'Entrar' }}
              </button>
            }

            <!-- Convite opcional (cadastro aberto): uma linha à parte, que vira campo. -->
            @if (creating() && !inviteRequired()) {
              <div class="invite-row">
                @if (showInvite()) {
                  <label>
                    <span>Código de convite (opcional)</span>
                    <input
                      type="text"
                      name="invite"
                      autocomplete="off"
                      autocapitalize="none"
                      spellcheck="false"
                      [(ngModel)]="invite"
                      [disabled]="busy()"
                    />
                  </label>
                } @else {
                  <span>Recebeu um código de convite?</span>
                  <button type="button" class="link" (click)="showInvite.set(true)">
                    Adicionar
                  </button>
                }
              </div>
            }
          </div>

          @if (creating()) {
            <p class="consent">
              Ao criar a conta você aceita os <a routerLink="/termos">termos de uso</a> e a
              <a routerLink="/privacidade">política de privacidade</a>.
            </p>
          }

          <p class="switch">
            {{
              creating()
                ? 'Já tem conta?'
                : inviteRequired()
                  ? 'Recebeu um convite?'
                  : 'Ainda não tem conta?'
            }}
            <button type="button" class="link" (click)="toggle()">
              {{ creating() ? 'Entrar' : 'Criar uma conta' }}
            </button>
          </p>

          <ul class="perks mobile-only">
            <li>Grátis para começar, sem cartão</li>
            <li>A IA escreve os cards, você aprova cada um</li>
            <li>No computador e no celular, com o mesmo histórico</li>
          </ul>
        </form>
      }
    </main>
  `,
})
export class SignIn {
  private readonly session = inject(Session);
  private readonly sync = inject(Sync);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  protected readonly email = signal('');
  protected readonly password = signal('');
  protected readonly invite = signal('');
  protected readonly creating = signal(false);
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);
  protected readonly notice = signal<string | null>(null);
  /** O login recusou por e-mail não confirmado: oferece mandar um código. */
  protected readonly unconfirmed = signal(false);
  /** Depois de criar a conta num servidor com confirmação: para quem foi o código. */
  protected readonly sentTo = signal<string | null>(null);
  /** O código de 6 dígitos do e-mail (espaços e traços são ignorados). */
  protected readonly code = signal('');
  protected readonly codeReady = computed(() => this.code().replace(/\D/g, '').length === 6);
  /**
   * Na dúvida, pede o convite: um campo a mais num servidor aberto custa menos
   * que um cadastro recusado sem explicação num fechado.
   */
  protected readonly inviteRequired = signal(true);
  /** O servidor só cria conta nova pelo Google (entrar com senha continua). */
  protected readonly emailSignup = signal(true);
  protected readonly googleOnly = computed(
    () => this.creating() && !this.emailSignup() && !!this.googleClientId(),
  );
  /** Cadastro aberto: o convite é opcional, escondido atrás de um link. */
  protected readonly showInvite = signal(false);
  /** O plano escolhido na landing: depois de entrar, a pessoa vai direto pagar. */
  private readonly plan = this.route.snapshot.queryParamMap.get('plano');
  protected readonly chosen = signal(CHOSEN[this.plan ?? ''] ?? null);
  /** O preço do plano escolhido, com o cupom da promoção se houver um valendo. */
  protected readonly chosenPrice = signal(CHOSEN[this.plan ?? '']?.price ?? '');
  private readonly credits = inject(Credits);

  protected readonly valid = computed(
    () =>
      this.email().includes('@') &&
      this.password().length >= 8 &&
      (!this.creating() || !this.inviteRequired() || this.invite().trim().length > 0),
  );

  constructor() {
    void this.credits.promo().then((promo) => {
      const off = promo?.plans.find((p) => p.tier === this.plan);
      if (promo && off) {
        this.chosenPrice.set(`${brl(off.price_cents)}/mês com o cupom ${promo.code}`);
      }
    });
    // "Tenho um convite" na landing abre direto em criar conta.
    const params = this.route.snapshot.queryParamMap;
    if (params.has('convite')) {
      this.creating.set(true);
      this.showInvite.set(true);
    }
    if (params.has('criar')) this.creating.set(true);
    this.session
      .options()
      .then((o) => {
        this.inviteRequired.set(o.invite_required);
        this.googleClientId.set(o.google_client_id ?? null);
        this.emailSignup.set(o.email_signup ?? true);
      })
      .catch(() => {
        /* offline ou servidor antigo: continua pedindo o convite */
      });
  }

  /** "Continuar com Google": o botão é o do próprio Google (regra deles). */
  protected readonly googleClientId = signal<string | null>(null);
  private readonly googleButton = viewChild<ElementRef<HTMLElement>>('googleButton');
  private readonly googleDrawn = effect(() => {
    const id = this.googleClientId();
    const slot = this.googleButton()?.nativeElement;
    if (!id || !slot) return;
    void loadGoogle().then((google) => {
      if (!google) return;
      google.accounts.id.initialize({
        client_id: id,
        callback: (r: { credential: string }) => void this.withGoogle(r.credential),
        ux_mode: 'popup',
        auto_select: false,
        cancel_on_tap_outside: true,
      });
      slot.replaceChildren();
      google.accounts.id.renderButton(slot, {
        // No escuro, o botão escuro do Google; no claro, o de contorno.
        theme: document.documentElement.dataset['tone'] === 'dark' ? 'filled_black' : 'outline',
        size: 'large',
        shape: 'pill',
        text: 'continue_with',
        logo_alignment: 'center',
        locale: 'pt-BR',
        width: Math.min(400, Math.max(240, slot.clientWidth)),
      });
    });
  });

  private async withGoogle(credential: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      await this.session.signInWithGoogle(credential, this.invite());
      await this.sync.syncNow();
      if (this.chosen())
        await this.router.navigate(['/carteira'], { queryParams: { plano: this.plan } });
      else await this.router.navigate(['/hoje']);
    } catch (e) {
      this.busy.set(false);
      this.problem.set(
        e instanceof ApiError && e.detail === 'invite_invalid'
          ? 'Esse código de convite não confere.'
          : e instanceof Offline
            ? 'Sem conexão com o servidor. Tente de novo.'
            : 'Não consegui entrar com o Google. Tente de novo.',
      );
    }
  }

  protected toggle(): void {
    this.creating.set(!this.creating());
    this.problem.set(null);
    this.notice.set(null);
    this.unconfirmed.set(false);
  }

  /** "E-mail errado? Trocar": volta ao formulário de criar conta, com o e-mail para corrigir. */
  protected backToSignIn(): void {
    this.sentTo.set(null);
    this.code.set('');
    this.creating.set(true);
    this.password.set('');
    this.notice.set(null);
    this.problem.set(null);
  }

  protected async submit(event: Event): Promise<void> {
    event.preventDefault();
    if (!this.valid() || this.busy()) return;

    this.busy.set(true);
    this.problem.set(null);
    this.notice.set(null);
    this.unconfirmed.set(false);
    const email = this.email().trim();

    try {
      if (this.creating()) {
        const outcome = await this.session.signUp(email, this.password(), this.invite());
        if (outcome === 'verification-sent') {
          this.busy.set(false);
          this.sentTo.set(email);
          return;
        }
      } else {
        await this.session.signIn(email, this.password());
      }

      // Puxar antes de mostrar Hoje: entrar e ver uma biblioteca vazia por dois
      // segundos parece perda de dados, ainda que nada tenha se perdido.
      await this.sync.syncNow();
      if (this.chosen())
        await this.router.navigate(['/carteira'], { queryParams: { plano: this.plan } });
      else await this.router.navigate(['/hoje']);
    } catch (e) {
      this.busy.set(false);
      if (e instanceof ApiError && e.detail === 'email_not_verified') {
        // Conta criada e nunca confirmada: vai para o código e manda um novo
        // (o de antes pode ter vencido).
        this.sentTo.set(email);
        void this.resend();
        return;
      }
      this.problem.set(explain(e, this.creating()));
    }
  }

  protected async confirmCode(event: Event): Promise<void> {
    event.preventDefault();
    const email = this.sentTo();
    if (!email || !this.codeReady() || this.busy()) return;
    this.busy.set(true);
    this.problem.set(null);
    this.notice.set(null);
    try {
      await this.session.confirmCode(email, this.code().replace(/\D/g, ''));
      await this.sync.syncNow();
      if (this.chosen())
        await this.router.navigate(['/carteira'], { queryParams: { plano: this.plan } });
      else await this.router.navigate(['/hoje']);
    } catch (e) {
      this.busy.set(false);
      this.problem.set(explainCode(e));
    }
  }

  protected async resend(): Promise<void> {
    const email = this.sentTo() ?? this.email().trim();
    if (!email.includes('@') || this.busy()) return;
    this.busy.set(true);
    this.notice.set(null);
    try {
      await this.session.resendVerification(email);
      this.problem.set(null);
      this.unconfirmed.set(false);
      this.notice.set(`Um código novo está a caminho de ${email}. Pode levar um minuto.`);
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
 * §10 — a copy é do cliente, nunca a prosa do servidor.
 *
 * Um 401 aqui não diz se o e-mail existe: dizer "esta conta não existe"
 * transforma o formulário num verificador de e-mails cadastrados.
 */
function explain(error: unknown, creating: boolean): string {
  if (error instanceof Offline) return 'Sem conexão com o servidor. Tente de novo.';
  if (error instanceof ApiError) {
    if (error.detail === 'invite_invalid') return 'Esse código de convite não confere.';
    if (error.detail === 'email_signup_closed') return 'Crie a conta com o Google.';
    if (error.detail === 'email_not_verified')
      return 'Falta confirmar o e-mail com o código que mandamos.';
    if (error.status === 409) return 'Já existe uma conta com este e-mail.';
    if (error.status === 401 || error.status === 403) return 'E-mail ou senha não conferem.';
    if (error.status === 422) return 'Confira o e-mail e use ao menos 8 caracteres na senha.';
    if (error.isTransient) return 'O servidor tropeçou. Tente de novo em instantes.';
  }
  return creating ? 'Não consegui criar a conta agora.' : 'Não consegui entrar agora.';
}

/** A recusa do código de confirmação, em português. */
function explainCode(error: unknown): string {
  if (error instanceof Offline) return 'Sem conexão com o servidor. Tente de novo.';
  if (error instanceof ApiError) {
    if (error.detail === 'code_expired') return 'Esse código venceu. Mande outro código.';
    if (error.detail === 'code_attempts')
      return 'Foram muitas tentativas com esse código. Mande um código novo.';
    if (error.detail === 'code_invalid') return 'Esse código não confere. Confira o e-mail.';
    if (error.isTransient) return 'O servidor tropeçou. Tente de novo em instantes.';
  }
  return 'Não consegui confirmar agora. Tente de novo.';
}

/** O script do botão do Google, carregado só quando a tela de entrar abre. */
interface GoogleIdentity {
  accounts: {
    id: {
      initialize(options: Record<string, unknown>): void;
      renderButton(parent: HTMLElement, options: Record<string, unknown>): void;
    };
  };
}
let googleScript: Promise<GoogleIdentity | null> | null = null;

function loadGoogle(): Promise<GoogleIdentity | null> {
  const ready = () => (window as unknown as { google?: GoogleIdentity }).google ?? null;
  if (ready()) return Promise.resolve(ready());
  return (googleScript ??= new Promise((resolve) => {
    const script = document.createElement('script');
    script.src = 'https://accounts.google.com/gsi/client';
    script.async = true;
    script.onload = () => resolve(ready());
    script.onerror = () => {
      googleScript = null;
      resolve(null);
    };
    document.head.appendChild(script);
  }));
}
