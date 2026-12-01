import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import type { ChatContext } from '../../core/chat';
import { ChatPanel } from '../chat/chat-panel';
import {
  type AttemptResult,
  type Question,
  ProvasApi,
  type SessionResult,
  type StudySession,
  blocks,
} from './provas-api';

/**
 * Uma sessão de questões: escolhe, confirma, vê a correção, segue. No fim,
 * o resumo — acertos, nota antes e depois, e os erros que viraram cards.
 *
 * A resposta certa só chega do servidor depois de responder. No computador,
 * as teclas A–E escolhem e Enter confirma ou passa para a próxima.
 */
@Component({
  selector: 'app-provas-session',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, ChatPanel],
  styleUrl: './provas.css',
  host: { '(document:keydown)': 'key($event)' },
  template: `
    @if (result(); as r) {
      <div class="stack result">
        <div class="sec tight">
          <p class="eyebrow">
            {{ r.kind === 'diagnostic' ? 'Diagnóstico concluído' : 'Sessão concluída' }}
          </p>
          <p class="figure">
            <span class="n">{{ r.correct }}</span>
            <span class="unit"
              >de {{ r.total }}
              @if (r.minutes) {
                · em {{ r.minutes }} min
              }
            </span>
          </p>
        </div>
        @if (r.estimate_after !== null) {
          <section class="tile pad sec tight">
            <p class="muted tiny">Nota estimada</p>
            <p class="score">
              @if (r.estimate_before !== null && r.estimate_before !== r.estimate_after) {
                {{ r.estimate_before }} <span class="arrow">→</span>
              }
              {{ r.estimate_after }}
            </p>
            @if (r.highlight) {
              <p class="muted">{{ r.highlight }}</p>
            }
          </section>
        } @else if (r.kind === 'diagnostic') {
          <p class="sub">
            Pronto: o plano já sabe de onde você parte. A nota estimada aparece quando houver umas 5
            questões em cada área.
          </p>
        }
        @if (r.topics.length) {
          <section class="sec">
            <p class="eyebrow">{{ r.topics.length === 1 ? 'No assunto' : 'Nos assuntos' }}</p>
            <div class="tile rows">
              @for (t of r.topics; track t.topic) {
                <div class="row">
                  <span>
                    <b>{{ t.name }}</b>
                    <small>
                      {{ t.correct }} de {{ t.total }} nesta sessão
                      @if (t.before !== null) {
                        · acerto {{ pct(t.before) }} → {{ pct(t.after) }}
                      } @else {
                        · acerto {{ pct(t.after) }}
                      }
                    </small>
                  </span>
                  <button
                    type="button"
                    class="tlink small"
                    (click)="more(t.topic)"
                    [disabled]="busy()"
                  >
                    Mais 5
                  </button>
                </div>
              }
            </div>
          </section>
        }
        @if (r.areas.length > 1 || !r.topics.length) {
          <section class="sec">
            <p class="eyebrow">Por área</p>
            <div class="tile rows">
              @for (a of r.areas; track a.area) {
                <div class="row">
                  <span class="rname">{{ a.name }}</span
                  ><b>{{ a.correct }} de {{ a.total }}</b>
                </div>
              }
              @if (r.retried; as rt) {
                <div class="row">
                  <span class="rname">{{ rt.name }}</span
                  ><b>{{ rt.correct }} de {{ rt.total }}</b>
                </div>
              }
            </div>
          </section>
        }
        @if (r.errors.length) {
          <section class="sec">
            <p class="eyebrow">{{ cardsOn() ? 'Seus erros viraram cards' : 'Seus erros' }}</p>
            <div class="tile rows">
              @for (e of r.errors; track e.attempt_id) {
                <div class="row">
                  <span>
                    <b [class.gone]="!cardOf(e.attempt_id, e.card_id)">{{ e.idea }}</b>
                    <small>{{ e.source }}</small>
                  </span>
                  <button
                    type="button"
                    class="tlink small"
                    (click)="toggleCard(e.attempt_id, e.card_id)"
                    [disabled]="busy()"
                  >
                    {{ cardOf(e.attempt_id, e.card_id) ? 'Remover' : 'Criar card' }}
                  </button>
                </div>
              }
            </div>
            <p class="muted">
              Os cards voltam na revisão de Hoje, no dia certo, em "Erros · Enem".
            </p>
          </section>
        }
        @if (r.next; as n) {
          <section class="tile pad sec tight">
            <p class="eyebrow">Próximo sugerido</p>
            <p class="next">{{ n.subject_name }} · {{ n.name }}</p>
            <p class="muted">{{ n.why }}</p>
            <button
              type="button"
              class="tlink small left"
              (click)="startNext(n.topic, n.count)"
              [disabled]="busy()"
            >
              Estudar agora
            </button>
          </section>
        }
        <div class="foot focus">
          <a class="btn" routerLink="/provas">Concluir</a>
          <div class="under">
            <a class="tlink quiet" routerLink="/provas/escolher">Escolher outro assunto</a>
            @if (r.errors.length) {
              <span class="muted tiny">Os erros voltam numa próxima sessão</span>
            }
          </div>
        </div>
      </div>
    } @else if (session(); as s) {
      @if (current(); as q) {
        <div class="qhead">
          <a class="close" routerLink="/provas" aria-label="Sair da sessão">
            <svg
              aria-hidden="true"
              width="20"
              height="20"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
            >
              <path d="M6 6l12 12M18 6 6 18" />
            </svg>
          </a>
          <p class="mono pos">{{ index() + 1 }} de {{ s.total }}</p>
          <span></span>
        </div>
        <div class="track" aria-hidden="true">
          <span [style.width.%]="((index() + (answered() ? 1 : 0)) / s.total) * 100"></span>
        </div>

        <article class="stack q">
          <div class="between">
            <p class="eyebrow">
              {{ q.subject_name ?? q.area_name }}
              @if (q.topic_name) {
                · {{ q.topic_name }}
              }
            </p>
            <button
              type="button"
              class="tlink small"
              (click)="why.set(!why())"
              [attr.aria-expanded]="why()"
            >
              {{ why() ? 'Fechar' : 'Por que esta questão?' }}
            </button>
          </div>
          @if (why()) {
            <div class="why">
              <p>{{ reasonText(q) }}</p>
              <p class="muted tiny">
                Enem {{ q.year }} · questão {{ q.number
                }}{{ q.origin === 'official' ? ', da prova oficial' : '' }}.
              </p>
            </div>
          }

          @if (contextBlocks().length) {
            <div class="context">
              @for (b of contextBlocks(); track $index) {
                @if (b.kind === 'p') {
                  <p>{{ b.text }}</p>
                } @else {
                  <img [src]="b.src" alt="Figura da questão" loading="lazy" />
                }
              }
            </div>
          }
          @if (q.stem) {
            <p class="stem">{{ q.stem }}</p>
          }

          <div class="alts" role="radiogroup" aria-label="Alternativas">
            @for (a of q.alternatives; track a.letter) {
              <button
                type="button"
                role="radio"
                class="alt"
                [class]="'alt ' + altState(a.letter)"
                [attr.aria-checked]="pick() === a.letter"
                [disabled]="answered()"
                (click)="choose(a.letter)"
              >
                <span class="letter">{{ a.letter }}</span>
                <span class="atext">
                  @if (a.image) {
                    <img [src]="a.image" [alt]="'Alternativa ' + a.letter" loading="lazy" />
                  }
                  @if (a.text) {
                    {{ a.text }}
                  }
                </span>
                <span class="mark" aria-hidden="true">{{ markOf(a.letter) }}</span>
              </button>
            }
          </div>

          @if (attempt(); as at) {
            <section class="tile pad sec feedback" aria-live="polite">
              <p [class]="at.correct ? 'verdict good' : 'verdict bad'">
                {{
                  at.correct
                    ? 'Você acertou.'
                    : at.choice
                      ? 'Resposta certa: ' + at.answer + '.'
                      : 'Em branco. A certa é a ' + at.answer + '.'
                }}
              </p>
              @if (at.explanation) {
                <p class="explain">{{ at.explanation }}</p>
              } @else {
                <p class="muted">
                  A explicação desta questão ainda está sendo preparada. Pergunte à IA se quiser
                  entender agora.
                </p>
              }
              @if (at.trap) {
                <p class="muted">{{ at.trap }}</p>
              }
              @if (!at.correct && cardOf(at.attempt_id, at.card_id)) {
                <p class="carded">
                  <span>Virou card em Erros · Enem</span>
                  <button
                    type="button"
                    class="tlink small"
                    (click)="toggleCard(at.attempt_id, at.card_id)"
                    [disabled]="busy()"
                  >
                    Desfazer
                  </button>
                </p>
              } @else if (!at.correct && cardsOn()) {
                <p class="carded">
                  <span>Card removido.</span>
                  <button
                    type="button"
                    class="tlink small"
                    (click)="toggleCard(at.attempt_id, at.card_id)"
                    [disabled]="busy()"
                  >
                    Criar de novo
                  </button>
                </p>
              }
              <div class="ask">
                <app-chat-panel
                  [context]="chatContext()"
                  [(open)]="chatOpen"
                  label="Perguntar à IA"
                />
              </div>
            </section>
          }
          @if (failure()) {
            <p class="error" role="alert">{{ failure() }}</p>
          }
        </article>

        <div class="foot focus">
          @if (answered()) {
            <button type="button" class="btn" (click)="next()" [disabled]="busy()">
              {{ isLast() ? (busy() ? 'Fechando…' : 'Ver resultado') : 'Próxima' }}
            </button>
          } @else {
            <button
              type="button"
              class="btn"
              [class.off]="!pick()"
              (click)="confirm()"
              [disabled]="busy()"
            >
              {{ busy() ? 'Corrigindo…' : 'Confirmar' }}
            </button>
          }
          <div class="under">
            @if (!answered()) {
              <button type="button" class="tlink quiet" (click)="blank()" [disabled]="busy()">
                Deixar em branco
              </button>
            } @else {
              <span></span>
            }
            <span class="keys muted tiny" aria-hidden="true">A–E escolhem · Enter confirma</span>
          </div>
        </div>
      }
    } @else if (failure()) {
      <p class="error" role="alert">{{ failure() }}</p>
      <a class="tlink" routerLink="/provas">Voltar para Provas</a>
    } @else {
      <p class="loading">Carregando…</p>
    }
  `,
  styles: `
    :host {
      max-width: 720px;
      margin: 0 auto;
    }
    .qhead {
      display: grid;
      grid-template-columns: 44px minmax(0, 1fr) 44px;
      align-items: center;
    }
    .close {
      width: 44px;
      height: 44px;
      display: grid;
      place-items: center;
      color: var(--mn-text);
      margin-left: -10px;
    }
    .pos {
      margin: 0;
      text-align: center;
      font-size: 12px;
      color: var(--mn-text-faint);
    }
    .track {
      height: 3px;
      border-radius: 3px;
      background: var(--mn-line);
      margin: 8px 0 22px;
    }
    .track span {
      display: block;
      height: 3px;
      border-radius: 3px;
      background: var(--mn-highlight);
      transition: width 0.2s;
    }
    .q {
      gap: 20px;
    }
    .between {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }
    .small {
      font-size: 13px;
    }
    .tiny {
      font-size: 12.5px;
    }
    .why {
      padding: 14px 16px;
      border-radius: 12px;
      background: var(--mn-surface-sunken);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .why p {
      margin: 0;
      font-size: 14px;
      line-height: 1.55;
      color: var(--mn-text-muted);
    }
    .context {
      display: flex;
      flex-direction: column;
      gap: 12px;
      font-family: var(--mn-font-content);
      font-size: 16px;
      line-height: 1.7;
      color: var(--mn-text-muted);
    }
    .context p {
      margin: 0;
      white-space: pre-line;
    }
    .context img,
    .atext img {
      max-width: 100%;
      height: auto;
      border-radius: 8px;
      background: #fff;
    }
    .stem {
      margin: 0;
      font-family: var(--mn-font-content);
      font-size: 19px;
      line-height: 1.5;
    }
    .alts {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .alt {
      width: 100%;
      display: grid;
      grid-template-columns: 30px minmax(0, 1fr) 18px;
      gap: 14px;
      align-items: center;
      min-height: 56px;
      padding: 10px 16px;
      border-radius: 12px;
      border: 1px solid var(--pv-line);
      background: var(--mn-surface-raised);
      color: var(--mn-text);
      font: inherit;
      font-size: 16px;
      line-height: 1.45;
      text-align: left;
      cursor: pointer;
      box-sizing: border-box;
    }
    .alt:disabled {
      cursor: default;
    }
    .letter {
      width: 30px;
      height: 30px;
      border-radius: 999px;
      display: grid;
      place-items: center;
      font-family: var(--mn-font-mono);
      font-size: 12.5px;
      font-weight: 500;
      background: var(--mn-surface-sunken);
      color: var(--mn-text-muted);
    }
    .alt.sel {
      border-color: var(--mn-highlight);
      background: var(--pv-pick);
    }
    .alt.sel .letter {
      background: var(--mn-highlight);
      color: #fff;
    }
    .alt.ok {
      border-color: color-mix(in srgb, var(--mn-good) 45%, var(--mn-surface-raised));
      background: var(--mn-good-bg);
    }
    .alt.ok .letter {
      background: var(--mn-good);
      color: #fff;
    }
    .alt.bad {
      border-color: color-mix(in srgb, var(--mn-again) 45%, var(--mn-surface-raised));
      background: var(--mn-again-bg);
    }
    .alt.bad .letter {
      background: var(--mn-again);
      color: #fff;
    }
    .alt.dim {
      color: var(--mn-text-quiet);
    }
    .mark {
      font-weight: 700;
    }
    .alt.ok .mark {
      color: var(--mn-good);
    }
    .alt.bad .mark {
      color: var(--mn-again);
    }
    .verdict {
      margin: 0;
      font-size: 16px;
      font-weight: 600;
    }
    .verdict.good {
      color: var(--mn-good);
    }
    .verdict.bad {
      color: var(--mn-again);
    }
    .explain {
      margin: 0;
      font-size: 15px;
      line-height: 1.6;
      color: var(--mn-text-muted);
    }
    .carded {
      margin: 0;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding: 10px 14px;
      border-radius: 10px;
      background: var(--mn-surface-sunken);
      font-size: 13.5px;
    }
    .ask {
      padding-top: 2px;
    }
    .center {
      text-align: center;
      padding: 4px 0;
    }
    .keys {
      text-align: center;
    }
    @media (max-width: 900px) {
      .keys {
        display: none;
      }
    }
    .score {
      margin: 0;
      font-size: 22px;
      letter-spacing: -0.02em;
    }
    .arrow {
      color: var(--mn-deco);
    }
    .rname {
      font-size: 15px;
    }
    .next {
      margin: 0;
      font-size: 17px;
      font-weight: 600;
    }
    .left {
      align-self: flex-start;
    }
    .gone {
      color: var(--mn-text-quiet);
      text-decoration: line-through;
    }
  `,
})
export class ProvasSession {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);

  readonly sessionId = input.required<string>();

  protected readonly session = signal<StudySession | null>(null);
  protected readonly index = signal(0);
  protected readonly pick = signal<string | null>(null);
  protected readonly attempts = signal<Record<string, AttemptResult>>({});
  /** Card de cada erro, por tentativa: o "Desfazer" muda isto sem recarregar. */
  protected readonly cards = signal<Record<string, string | null>>({});
  protected readonly busy = signal(false);
  protected readonly why = signal(false);
  protected readonly chatOpen = signal(false);
  protected readonly failure = signal<string | null>(null);
  protected readonly result = signal<SessionResult | null>(null);
  protected readonly cardsOn = signal(true);
  private shownAt = Date.now();

  protected readonly current = computed<Question | null>(
    () => this.session()?.questions[this.index()] ?? null,
  );
  protected readonly attempt = computed<AttemptResult | null>(() => {
    const q = this.current();
    return q ? (this.attempts()[q.id] ?? null) : null;
  });
  protected readonly answered = computed(() => this.attempt() !== null);
  protected readonly isLast = computed(
    () => this.index() === (this.session()?.questions.length ?? 1) - 1,
  );
  protected readonly contextBlocks = computed(() => blocks(this.current()?.context));

  protected readonly chatContext = computed<ChatContext>(() => {
    const q = this.current();
    const at = this.attempt();
    if (!q) return { kind: 'home' };
    const alts = q.alternatives.map((a) => `${a.letter}) ${a.text ?? '[imagem]'}`).join('\n');
    const context = blocks(q.context)
      .filter((b) => b.kind === 'p')
      .map((b) => (b as { text: string }).text)
      .join('\n');
    return {
      kind: 'card',
      cardId: q.id,
      deck: `Enem ${q.year} · ${q.area_name}`,
      question: `${context}\n\n${q.stem ?? ''}\n\n${alts}`.trim().slice(0, 1900),
      answer: at
        ? `Gabarito: ${at.answer}. ${at.choice ? `A pessoa marcou ${at.choice}.` : 'A pessoa deixou em branco.'} ${at.explanation ?? ''}`.slice(
            0,
            1900,
          )
        : undefined,
      revealed: at !== null,
    };
  });

  constructor() {
    effect(() => {
      const id = this.sessionId();
      untracked(() => void this.load(id));
    });
  }

  private async load(id: string): Promise<void> {
    try {
      const s = await this.api.session(id);
      const done: Record<string, AttemptResult> = {};
      const cards: Record<string, string | null> = {};
      for (const q of s.questions) {
        if (q.result) {
          done[q.id] = q.result;
          cards[q.result.attempt_id] = q.result.card_id;
        }
      }
      this.session.set(s);
      this.attempts.set(done);
      this.cards.set(cards);
      const first = s.questions.findIndex((q) => !q.result);
      if (first < 0 && s.questions.length) {
        await this.finish();
        return;
      }
      this.index.set(Math.max(0, first));
      this.shownAt = Date.now();
    } catch {
      this.failure.set('Não deu para abrir esta sessão.');
    }
  }

  protected reasonText(q: Question): string {
    const parts: string[] = [];
    if (q.reason === 'retry')
      parts.push('Você errou esta questão antes. Ela voltou para ver se ficou.');
    else if (q.reason === 'diagnostic')
      parts.push('Faz parte do diagnóstico: três questões de cada área.');
    if (q.topic_name && q.topic_presence) {
      parts.push(`${q.topic_name} caiu em ${q.topic_presence} das últimas 10 provas.`);
    }
    if (q.reason === 'plan' && !parts.length)
      parts.push('Escolhida pelo seu plano: o que mais cai e onde você mais erra.');
    if (q.reason === 'plan' && parts.length) parts.unshift('Escolhida pelo seu plano.');
    return parts.join(' ');
  }

  protected altState(letter: string): string {
    const at = this.attempt();
    if (!at) return this.pick() === letter ? 'sel' : '';
    if (letter === at.answer) return 'ok';
    if (letter === at.choice) return 'bad';
    return 'dim';
  }

  protected markOf(letter: string): string {
    const at = this.attempt();
    if (!at) return '';
    if (letter === at.answer) return '✓';
    if (letter === at.choice) return '✕';
    return '';
  }

  protected cardOf(attemptId: string, fallback: string | null): string | null {
    const cards = this.cards();
    return attemptId in cards ? cards[attemptId] : fallback;
  }

  protected choose(letter: string): void {
    if (this.answered() || this.busy()) return;
    this.pick.set(letter);
  }

  protected confirm(): Promise<void> {
    return this.send(this.pick());
  }

  protected blank(): Promise<void> {
    return this.send(null);
  }

  private async send(choice: string | null): Promise<void> {
    const s = this.session();
    const q = this.current();
    if (!s || !q || this.answered() || this.busy()) return;
    this.busy.set(true);
    this.failure.set(null);
    try {
      const at = await this.api.answer(s.id, q.id, choice, Date.now() - this.shownAt);
      this.attempts.update((v) => ({ ...v, [q.id]: at }));
      this.cards.update((v) => ({ ...v, [at.attempt_id]: at.card_id }));
      if (!at.correct && at.card_id === null) this.cardsOn.set(false);
    } catch {
      this.failure.set('Não deu para enviar a resposta. Confira a conexão e tente de novo.');
    } finally {
      this.busy.set(false);
    }
  }

  protected async next(): Promise<void> {
    if (this.isLast()) {
      await this.finish();
      return;
    }
    this.index.update((i) => i + 1);
    this.pick.set(null);
    this.why.set(false);
    this.chatOpen.set(false);
    this.shownAt = Date.now();
    window.scrollTo({ top: 0 });
  }

  private async finish(): Promise<void> {
    const s = this.session();
    if (!s) return;
    this.busy.set(true);
    try {
      const r = await this.api.finish(s.id);
      this.result.set(r);
      window.scrollTo({ top: 0 });
    } catch {
      this.failure.set('Não deu para fechar a sessão agora. Tente de novo.');
    } finally {
      this.busy.set(false);
    }
  }

  protected async toggleCard(attemptId: string, fallback: string | null): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      const has = this.cardOf(attemptId, fallback);
      const { card_id } = has
        ? await this.api.removeCard(attemptId)
        : await this.api.restoreCard(attemptId);
      this.cards.update((v) => ({ ...v, [attemptId]: card_id }));
    } catch {
      this.failure.set('Não deu para mudar o card agora.');
    } finally {
      this.busy.set(false);
    }
  }

  protected pct(value: number): string {
    return `${Math.round(value * 100)}%`;
  }

  /** "Mais 5 deste assunto" e "Próximo sugerido": uma sessão nova, já aberta. */
  protected more(topic: string): Promise<void> {
    return this.openTopic(topic, 5);
  }

  protected startNext(topic: string, count: number): Promise<void> {
    return this.openTopic(topic, count);
  }

  private async openTopic(topic: string, count: number): Promise<void> {
    this.busy.set(true);
    this.failure.set(null);
    try {
      const s = await this.api.startSession('custom', { topics: [topic], count });
      this.result.set(null);
      this.session.set(null);
      this.pick.set(null);
      this.why.set(false);
      void this.router.navigate(['/provas/sessao', s.id]);
    } catch {
      this.failure.set('Não deu para montar a próxima sessão agora.');
    } finally {
      this.busy.set(false);
    }
  }

  protected key(event: KeyboardEvent): void {
    if (this.result() || !this.current() || this.chatOpen()) return;
    const target = event.target as HTMLElement | null;
    if (
      target &&
      (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)
    )
      return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const letter = event.key.toUpperCase();
    if (!this.answered() && 'ABCDE'.includes(letter) && letter.length === 1) {
      if (this.current()!.alternatives.some((a) => a.letter === letter)) {
        this.pick.set(letter);
        event.preventDefault();
      }
      return;
    }
    if (event.key === 'Enter') {
      event.preventDefault();
      if (this.answered()) void this.next();
      else if (this.pick()) void this.confirm();
    }
  }
}
