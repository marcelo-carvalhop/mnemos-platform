import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Session } from '../../core/session';

/**
 * O terminal e-ink: esgotado, com "Avise-me". Saiu da landing (um aparelho
 * caro e esgotado no meio da página distraía quem ainda nem criou conta) e
 * ficou aqui, ligado pelo rodapé.
 */
@Component({
  selector: 'app-terminal-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <header class="top">
      <div class="row">
        <a class="brand" routerLink="/">
          <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none">
            <rect
              x="3"
              y="6"
              width="14"
              height="14"
              rx="3"
              stroke="currentColor"
              stroke-width="1.8"
            />
            <rect x="7" y="2" width="14" height="14" rx="3" fill="#2f5ba6" />
          </svg>
          Mnemos
        </a>
        <a class="back" routerLink="/">Voltar para o início</a>
      </div>
    </header>
    <main class="terminal">
      <figure class="shot">
        <img
          src="/landing/device-terminal.webp"
          width="560"
          height="1046"
          alt="O terminal Mnemos: tela de tinta eletrônica mostrando a fila de hoje"
        />
      </figure>
      <div class="copy">
        <p class="eyebrow">Terminal Mnemos</p>
        <h1>Estude sem abrir o celular.</h1>
        <p class="body">
          Uma tela de tinta eletrônica só para os seus cards: sem notificações e sem brilho na cara.
          Fica na mesa, mostra os cards do dia e, quando você responde, o celular e o computador já
          sabem. Não é preciso ter um para usar o Mnemos.
        </p>
        <div class="buy">
          <p class="price">R$ 1.299,90</p>
          <span class="soldout">Esgotado</span>
        </div>
        @if (sent(); as address) {
          <p class="done" role="status">
            Pronto. Avisamos <strong>{{ address }}</strong> quando chegar o próximo lote.
          </p>
        } @else {
          <form class="notify" (submit)="notify($event)">
            <label class="mn-sr-only" for="terminal-email">Seu e-mail</label>
            <input
              id="terminal-email"
              type="email"
              name="email"
              autocomplete="email"
              placeholder="seu@email.com"
              required
              [value]="email()"
              (input)="email.set($any($event.target).value)"
            />
            <button type="submit" [disabled]="busy()">
              {{ busy() ? 'Enviando…' : 'Avise-me' }}
            </button>
          </form>
          @if (problem(); as p) {
            <p class="problem" role="alert">{{ p }}</p>
          }
          <p class="fine">
            Acabou o estoque. Deixe seu e-mail e avisamos quando chegar o próximo lote. Só isso, sem
            propaganda.
          </p>
        }
      </div>
    </main>
  `,
  styles: `
    :host {
      display: block;
      min-height: 100vh;
      background: #fafbfc;
      color: #0f1c3d;
      font-family: Geist, ui-sans-serif, system-ui, sans-serif;
      -webkit-font-smoothing: antialiased;
    }
    .top {
      border-bottom: 1px solid #ecf0f3;
    }
    .row,
    .terminal {
      max-width: 1000px;
      margin: 0 auto;
      padding-inline: 20px;
    }
    .row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      min-height: 56px;
    }
    .brand {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-size: 18px;
      font-weight: 600;
      color: inherit;
      text-decoration: none;
    }
    .back {
      font-size: 14px;
      color: #39445f;
      text-decoration: none;
    }
    .terminal {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 32px 56px;
      align-items: center;
      padding-block: 48px;
    }
    .shot {
      margin: 0;
      display: flex;
      justify-content: center;
    }
    .shot img {
      width: min(320px, 100%);
      height: auto;
    }
    .copy {
      display: flex;
      flex-direction: column;
      gap: 16px;
      min-width: 0;
    }
    .eyebrow {
      margin: 0;
      font-family: 'Geist Mono', ui-monospace, monospace;
      font-size: 12px;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: #2f5ba6;
    }
    h1 {
      margin: 0;
      font-size: clamp(28px, 3.4vw, 40px);
      font-weight: 600;
      letter-spacing: -0.025em;
      line-height: 1.1;
    }
    .body,
    .fine {
      margin: 0;
      line-height: 1.55;
      color: #53687b;
    }
    .body {
      font-size: 16px;
    }
    .fine {
      font-size: 13.5px;
    }
    .buy {
      display: flex;
      align-items: center;
      gap: 12px 16px;
      flex-wrap: wrap;
    }
    .price {
      margin: 0;
      font-size: 32px;
      letter-spacing: -0.03em;
    }
    .soldout {
      font-family: 'Geist Mono', ui-monospace, monospace;
      font-size: 11px;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #a2432a;
      background: #fcf3ef;
      border-radius: 999px;
      padding: 5px 12px;
    }
    .notify {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }
    input {
      flex: 1 1 220px;
      min-width: 0;
      min-height: 50px;
      padding: 0 18px;
      box-sizing: border-box;
      border: 1px solid #e0e6ec;
      border-radius: 999px;
      background: #fff;
      color: #0f1c3d;
      font: inherit;
      font-size: 16px;
    }
    input:focus {
      outline: none;
      border-color: #0f1c3d;
      box-shadow: 0 0 0 3px rgba(15, 28, 61, 0.1);
    }
    button {
      flex: 0 0 auto;
      min-height: 50px;
      padding: 0 24px;
      border: 0;
      border-radius: 999px;
      background: #0f1c3d;
      color: #fff;
      font: inherit;
      font-weight: 500;
      cursor: pointer;
    }
    button:disabled {
      opacity: 0.6;
    }
    .done,
    .problem {
      margin: 0;
      font-size: 15px;
    }
    .problem {
      color: #a2432a;
    }
    @media (max-width: 480px) {
      button {
        flex: 1 1 100%;
      }
    }
  `,
})
export class TerminalPage {
  private readonly session = inject(Session);
  protected readonly email = signal('');
  protected readonly busy = signal(false);
  protected readonly sent = signal<string | null>(null);
  protected readonly problem = signal<string | null>(null);

  protected async notify(event: Event): Promise<void> {
    event.preventDefault();
    const email = this.email().trim();
    if (!email.includes('@') || this.busy()) {
      this.problem.set('Confira o e-mail.');
      return;
    }
    this.busy.set(true);
    this.problem.set(null);
    try {
      await this.session.joinWaitlist(email, 'terminal');
      this.sent.set(email);
    } catch {
      this.problem.set('Não consegui registrar agora. Tente de novo em instantes.');
    } finally {
      this.busy.set(false);
    }
  }
}
