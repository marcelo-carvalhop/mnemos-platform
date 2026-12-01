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
import { ApiError } from '../../core/api';
import { type Area, ProvasApi, type TopicCatalog, type TopicChoice } from './provas-api';

const COUNTS = [5, 10, 20];

/**
 * Escolher o que estudar hoje: área, matéria e um ou mais assuntos, quantas
 * questões, se as erradas entram e a ordem. É o estudo do dia a dia; a
 * sessão misturada, como na prova, é outra opção na aba.
 */
@Component({
  selector: 'app-provas-choose',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  styleUrl: './provas.css',
  template: `
    <div class="stack">
      <a class="back" routerLink="/provas">‹ Provas</a>
      <div class="sec tight">
        <h1 class="t">O que você vai estudar?</h1>
        <p class="sub">
          Escolha um ou mais assuntos. As questões são de provas anteriores
          {{
            catalog()?.exam_name === 'Enem'
              ? 'do Enem'
              : 'da ' + catalog()?.exam_name + ' e do Enem'
          }}.
        </p>
      </div>

      @if (catalog(); as c) {
        @if (!c.ready) {
          <p class="sub">
            Os assuntos das questões ainda estão sendo organizados. Enquanto isso, a sessão do dia
            mistura as áreas.
          </p>
        } @else {
          <div class="areas" role="tablist" aria-label="Área">
            @for (a of c.areas; track a.area) {
              <button
                type="button"
                role="tab"
                [attr.aria-selected]="area() === a.area"
                (click)="area.set(a.area)"
              >
                {{ short(a.name) }}
                @if (pickedIn(a.area); as n) {
                  <span class="dot" [attr.aria-label]="n + ' escolhidos'"></span>
                }
              </button>
            }
          </div>

          @for (s of subjects(); track s.subject) {
            <section class="sec">
              <div class="between">
                <h2 class="t">{{ s.name }}</h2>
                <button type="button" class="tlink small" (click)="toggleAll(s.topics)">
                  {{ allOn(s.topics) ? 'Tirar todos' : 'Todos' }}
                </button>
              </div>
              <div class="tile rows">
                @for (t of s.topics; track t.topic) {
                  <button
                    type="button"
                    class="row pick"
                    [attr.data-topic]="t.topic"
                    role="checkbox"
                    [attr.aria-checked]="picked().has(t.topic)"
                    (click)="toggle(t.topic)"
                    [disabled]="!t.available && !t.answered"
                  >
                    <span class="box" aria-hidden="true">
                      @if (picked().has(t.topic)) {
                        ✓
                      }
                    </span>
                    <span>
                      <b>{{ t.name }}</b>
                      <small>{{ detail(t) }}</small>
                    </span>
                  </button>
                }
              </div>
            </section>
          }
        }
      } @else if (failure()) {
        <p class="error" role="alert">{{ failure() }}</p>
      } @else {
        <p class="loading">Carregando…</p>
      }

      @if (catalog()?.ready) {
        @if (failure()) {
          <p class="error" role="alert">{{ failure() }}</p>
        }
        <div class="foot">
          @if (picked().size) {
            <div class="opts-row" role="group" aria-label="Opções da sessão">
              <span class="muted small">Questões</span>
              @for (n of counts; track n) {
                <button
                  type="button"
                  class="mini"
                  [attr.aria-pressed]="count() === n"
                  (click)="count.set(n)"
                >
                  {{ n }}
                </button>
              }
              <span class="gap"></span>
              <button
                type="button"
                class="mini"
                [attr.aria-pressed]="wrong()"
                (click)="wrong.set(!wrong())"
                title="Até um terço da sessão, para ver se ficou"
              >
                + erradas
              </button>
              <button
                type="button"
                class="mini"
                [attr.aria-pressed]="order() === 'recent'"
                (click)="order.set(order() === 'recent' ? 'mixed' : 'recent')"
              >
                Recentes primeiro
              </button>
            </div>
          }
          <button type="button" class="btn" [disabled]="!picked().size || busy()" (click)="start()">
            {{ busy() ? 'Montando…' : cta() }}
          </button>
          <div class="under">
            <span class="muted small">{{ summary() }}</span>
            @if (picked().size) {
              <button type="button" class="tlink quiet" (click)="clear()">Limpar</button>
            }
          </div>
        </div>
      }
    </div>
  `,
  styles: `
    .areas {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 2px;
      padding: 3px;
      border-radius: 999px;
      background: var(--mn-surface-sunken);
    }
    .areas button {
      position: relative;
      min-height: 38px;
      border: 0;
      border-radius: 999px;
      background: transparent;
      color: var(--mn-text-muted);
      font: inherit;
      font-size: 13.5px;
      cursor: pointer;
    }
    .areas button[aria-selected='true'] {
      background: var(--mn-surface-raised);
      color: var(--mn-text);
      font-weight: 600;
      box-shadow: 0 1px 2px rgba(15, 28, 61, 0.1);
    }
    /* Marca de que há assunto escolhido na área; sem número, para caber. */
    .dot {
      position: absolute;
      top: 6px;
      right: 10px;
      width: 7px;
      height: 7px;
      border-radius: 999px;
      background: var(--mn-highlight);
    }
    .between {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
    }
    .small {
      font-size: 13.5px;
    }
    .row.pick {
      grid-template-columns: 24px minmax(0, 1fr);
      cursor: pointer;
    }
    .row.pick:disabled {
      opacity: 0.45;
      cursor: default;
    }
    .box {
      width: 22px;
      height: 22px;
      border-radius: 6px;
      border: 2px solid var(--mn-line-strong);
      display: grid;
      place-items: center;
      font-size: 13px;
      font-weight: 700;
      color: #fff;
      box-sizing: border-box;
    }
    .row.pick[aria-checked='true'] .box {
      background: var(--mn-highlight);
      border-color: var(--mn-highlight);
    }
    .row.pick[aria-checked='true'] {
      background: var(--pv-pick);
    }
    .opts-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
    }
    .opts-row .gap {
      flex: 1;
    }
    .mini {
      min-height: 34px;
      padding: 0 12px;
      border-radius: 999px;
      border: 1px solid var(--mn-line);
      background: var(--mn-surface-raised);
      color: var(--mn-text);
      font: inherit;
      font-size: 13px;
      cursor: pointer;
    }
    .mini[aria-pressed='true'] {
      border-color: var(--mn-highlight);
      background: var(--pv-pick);
      color: var(--pv-tone-ink);
      font-weight: 500;
    }
    .toggle {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }
    .toggle b {
      display: block;
      font-size: 15px;
      font-weight: 500;
    }
    .toggle small {
      display: block;
      margin-top: 2px;
      font-size: 13px;
      color: var(--mn-text-faint);
    }
  `,
})
export class ProvasChoose {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);

  /** `?assunto=` já marca um assunto (vindo do raio-x ou da prontidão). */
  readonly assunto = input<string | undefined>();

  protected readonly catalog = signal<TopicCatalog | null>(null);
  protected readonly area = signal<Area>('natureza');
  protected readonly picked = signal<Set<string>>(new Set());
  protected readonly count = signal(10);
  protected readonly wrong = signal(true);
  protected readonly order = signal<'mixed' | 'recent'>('mixed');
  protected readonly busy = signal(false);
  protected readonly failure = signal<string | null>(null);
  protected readonly counts = COUNTS;

  private readonly byTopic = computed(() => {
    const map = new Map<string, { area: Area; t: TopicChoice }>();
    for (const a of this.catalog()?.areas ?? [])
      for (const s of a.subjects) for (const t of s.topics) map.set(t.topic, { area: a.area, t });
    return map;
  });
  protected readonly subjects = computed(
    () => this.catalog()?.areas.find((a) => a.area === this.area())?.subjects ?? [],
  );
  private readonly fresh = computed(() =>
    [...this.picked()].reduce((n, t) => n + (this.byTopic().get(t)?.t.available ?? 0), 0),
  );
  protected readonly cta = computed(() => {
    if (!this.picked().size) return 'Escolha um assunto';
    const n = Math.min(this.count(), this.fresh() + (this.wrong() ? this.count() : 0));
    return `Estudar ${n} ${n === 1 ? 'questão' : 'questões'}`;
  });
  protected readonly summary = computed(() => {
    const names = [...this.picked()].map((t) => this.byTopic().get(t)?.t.name ?? t);
    if (!names.length) return 'Nenhum assunto escolhido';
    if (names.length <= 2) return names.join(' e ');
    return `${names.length} assuntos escolhidos`;
  });

  constructor() {
    this.api.topics().then(
      (c) => {
        this.catalog.set(c);
        const first = c.areas[0]?.area;
        if (first && !c.areas.some((a) => a.area === this.area())) this.area.set(first);
        this.preselect();
      },
      (error) => {
        if (error instanceof ApiError && error.detail === 'goal_missing') {
          void this.router.navigateByUrl('/provas/comecar');
          return;
        }
        this.failure.set('Não deu para carregar os assuntos agora.');
      },
    );
    effect(() => {
      this.assunto();
      untracked(() => this.preselect());
    });
  }

  private preselect(): void {
    const t = this.assunto();
    const hit = t ? this.byTopic().get(t) : undefined;
    if (!hit) return;
    this.area.set(hit.area);
    this.picked.set(new Set([t!]));
    // Chegando pelo raio-x, o assunto marcado aparece na tela.
    setTimeout(() =>
      document
        .querySelector(`[data-topic="${t}"]`)
        ?.scrollIntoView({ block: 'center', behavior: 'smooth' }),
    );
  }

  protected short(name: string): string {
    return name.replace('Ciências da ', '').replace('Ciências ', '');
  }

  protected pickedIn(area: Area): number {
    let n = 0;
    for (const t of this.picked()) if (this.byTopic().get(t)?.area === area) n++;
    return n;
  }

  protected detail(t: TopicChoice): string {
    const parts = [`cai em ${t.presence} de ${this.catalog()?.editions ?? 10} provas`];
    parts.push(
      t.available ? `${t.available} ${t.available === 1 ? 'nova' : 'novas'}` : 'todas feitas',
    );
    if (t.accuracy !== null) parts.push(`você acerta ${Math.round(t.accuracy * 100)}%`);
    return parts.join(' · ');
  }

  protected toggle(topic: string): void {
    this.picked.update((set) => {
      const next = new Set(set);
      if (next.has(topic)) next.delete(topic);
      else next.add(topic);
      return next;
    });
  }

  protected allOn(topics: TopicChoice[]): boolean {
    return topics.every((t) => this.picked().has(t.topic));
  }

  protected toggleAll(topics: TopicChoice[]): void {
    const on = this.allOn(topics);
    this.picked.update((set) => {
      const next = new Set(set);
      for (const t of topics) {
        if (on) next.delete(t.topic);
        else if (t.available || t.answered) next.add(t.topic);
      }
      return next;
    });
  }

  protected clear(): void {
    this.picked.set(new Set());
  }

  protected async start(): Promise<void> {
    this.busy.set(true);
    this.failure.set(null);
    try {
      const s = await this.api.startSession('custom', {
        topics: [...this.picked()],
        count: this.count(),
        include_wrong: this.wrong(),
        order: this.order(),
      });
      void this.router.navigate(['/provas/sessao', s.id]);
    } catch (error) {
      this.failure.set(
        error instanceof ApiError && error.detail === 'no_questions'
          ? 'Você já respondeu todas desses assuntos. Escolha outro ou inclua as que errou.'
          : 'Não deu para montar a sessão agora. Tente de novo.',
      );
      this.busy.set(false);
    }
  }
}
