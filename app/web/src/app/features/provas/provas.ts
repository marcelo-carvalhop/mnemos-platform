import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { Router, RouterLink } from '@angular/router';
import { ApiError } from '../../core/api';
import { ProvasApi, type Home, plural } from './provas-api';

/**
 * A aba Provas: a sessão de hoje, a nota estimada contra a meta, a semana e
 * os caminhos para o raio-x e os treinos. Sem objetivo, manda para o começo.
 */
@Component({
  selector: 'app-provas',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DecimalPipe],
  styleUrl: './provas.css',
  template: `
    @if (home(); as h) {
      <div class="stack">
        <header class="headrow">
          <div class="sec tight">
            <h1 class="t big">Provas</h1>
            <p class="muted lead">
              {{ h.goal.exam === 'psum' ? 'Vestibular da Unit' : 'Enem' }} · {{ courseLine() }} ·
              faltam
              {{ plural(h.days_left, 'dia', 'dias') }}
            </p>
          </div>
          <a class="gear" routerLink="/provas/ajustes" aria-label="Ajustes do módulo">
            <svg
              aria-hidden="true"
              width="20"
              height="20"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
            >
              <path d="M4 7h10M18 7h2M4 17h4M12 17h8" />
              <circle cx="16" cy="7" r="2" />
              <circle cx="10" cy="17" r="2" />
            </svg>
          </a>
        </header>

        <section class="tile pad sec today">
          <div class="between">
            <p class="eyebrow">{{ todayLabel() }}</p>
            <span class="mono small">semana {{ h.week_index }}</span>
          </div>
          @if (h.today.finished) {
            <p class="figure">
              <span class="n">{{ h.today.done }}</span>
              <span class="unit">questões feitas hoje</span>
            </p>
            <p class="muted">
              Sessão de hoje concluída. Amanhã tem mais, e seus erros já estão na revisão.
            </p>
            <button type="button" class="btn" (click)="extra()" [disabled]="starting()">
              {{ starting() ? 'Montando…' : 'Fazer mais questões' }}
            </button>
          } @else if (h.today.topic_name) {
            <h2 class="topic">
              <span class="subj">{{ h.today.subject_name }}</span>
              {{ h.today.topic_name }}
            </h2>
            <p class="unit-line">
              {{ remaining() }} {{ remaining() === 1 ? 'questão' : 'questões' }} · cerca de
              {{ h.today.minutes }} min
              @if (h.today.done) {
                · {{ h.today.done }} de {{ h.today.total }} feitas
              }
            </p>
            <p class="muted">{{ h.today.why }}</p>
            <button type="button" class="btn" (click)="start()" [disabled]="starting()">
              {{ starting() ? 'Montando…' : h.today.done ? 'Continuar' : 'Começar' }}
            </button>
            @if (!h.today.done) {
              <a class="tlink center" routerLink="/provas/escolher">Escolher outro assunto</a>
            }
          } @else {
            <p class="figure">
              <span class="n">{{ remaining() }}</span>
              <span class="unit">
                {{ remaining() === 1 ? 'questão' : 'questões' }} · {{ h.today.minutes }} min
              </span>
            </p>
            @if (h.today.mix.length) {
              <div class="chips">
                @for (m of h.today.mix; track m.label) {
                  <span class="chip">{{ m.label }} {{ m.count }}</span>
                }
              </div>
            }
            <p class="muted">{{ h.today.why }}</p>
            <button type="button" class="btn" (click)="start()" [disabled]="starting()">
              {{ starting() ? 'Montando…' : h.today.done ? 'Continuar' : 'Começar' }}
            </button>
          }
          @if (failure()) {
            <p class="error" role="alert">{{ failure() }}</p>
          }
        </section>

        <a class="sec plain" routerLink="/provas/prontidao">
          <div class="between">
            <p class="eyebrow">
              {{ h.estimate.method === 'points' ? 'Pontos estimados' : 'Nota estimada' }}
            </p>
            <span class="tlink small">Detalhes</span>
          </div>
          @if (h.estimate.method === 'points' && h.estimate.weighted !== null) {
            <p class="figure">
              <span class="n md">{{ h.estimate.weighted }}</span>
              <span class="unit small">
                de {{ h.estimate.max }} pontos na 1ª fase · cerca de {{ h.estimate.hits }} de
                {{ h.estimate.hits_max }} acertos
              </span>
            </p>
            <div class="meter" aria-hidden="true">
              <span [style.width.%]="(h.estimate.weighted / (h.estimate.max || 1)) * 100"></span>
            </div>
          } @else if (h.estimate.weighted !== null) {
            <p class="figure">
              <span class="n md">{{ h.estimate.weighted }}</span>
              <span class="unit small">
                @if (h.estimate.cutoff) {
                  meta ≈ {{ h.estimate.cutoff | number: '1.0-0' }}
                }
                @if (h.estimate.change_30d) {
                  · {{ h.estimate.change_30d > 0 ? '+' : '' }}{{ h.estimate.change_30d }} no mês
                }
              </span>
            </p>
            @if (h.estimate.cutoff) {
              <div class="meter" aria-hidden="true">
                <span [style.width.%]="scale(h.estimate.weighted)"></span>
                <u [style.left.%]="scale(h.estimate.cutoff)"></u>
              </div>
            }
          } @else {
            <p class="muted">
              Aparece depois de 5 questões em cada área.
              @if (h.estimate.cutoff) {
                Meta: {{ h.estimate.cutoff | number: '1.0-0' }}.
              }
            </p>
          }
        </a>

        @if (h.week.length) {
          <section class="sec">
            <p class="eyebrow">Esta semana</p>
            <div class="week" [style.--cols]="h.week.length">
              @for (d of h.week; track d.label) {
                <span [class]="d.state"><i></i>{{ d.label }}</span>
              }
            </div>
          </section>
        }

        <nav class="tile rows" aria-label="Mais do módulo">
          <a class="row" routerLink="/provas/raio-x">
            <span
              ><b>Raio-x · {{ h.goal.exam_name }}</b
              ><small>O que mais cai e como cobra</small></span
            >
            <span class="chev" aria-hidden="true">›</span>
          </a>
          @if (h.error_cards > 0) {
            <button type="button" class="row" (click)="start('retry')">
              <span><b>Refazer os que errei</b><small>Sem esperar a vez deles</small></span>
              <span class="chev" aria-hidden="true">›</span>
            </button>
          }
          <a class="row" routerLink="/provas/escolher">
            <span
              ><b>Escolher o que estudar</b><small>Matéria e assuntos, do seu jeito</small></span
            >
            <span class="chev" aria-hidden="true">›</span>
          </a>
          <button type="button" class="row" (click)="start('mixed')" [disabled]="starting()">
            <span><b>Misturado, como na prova</b><small>Todas as áreas numa sessão</small></span>
            <span class="chev" aria-hidden="true">›</span>
          </button>
          <a class="row" routerLink="/provas/pesos">
            <span><b>Ajustar pesos</b><small>Mais ou menos de cada matéria</small></span>
            <span class="chev" aria-hidden="true">›</span>
          </a>
        </nav>

        @if (h.error_cards > 0) {
          <p class="muted small">
            {{
              plural(h.error_cards, 'questão errada virou card', 'questões erradas viraram cards')
            }}
            e {{ h.error_cards === 1 ? 'volta' : 'voltam' }} na revisão de
            <a routerLink="/hoje">Hoje</a>.
          </p>
        }
      </div>
    } @else if (failure()) {
      <p class="error" role="alert">{{ failure() }}</p>
    } @else {
      <p class="loading">Carregando…</p>
    }
  `,
  styles: `
    .headrow {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
    }
    h1.big {
      font-size: 32px;
    }
    .lead {
      font-size: 14.5px;
    }
    .gear {
      width: 44px;
      height: 44px;
      display: grid;
      place-items: center;
      border-radius: 999px;
      color: var(--mn-text-muted);
    }
    .gear:hover {
      background: var(--mn-surface-sunken);
    }
    .between {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
    }
    .small {
      font-size: 13px;
    }
    .mono.small {
      color: var(--mn-text-faint);
      font-size: 12px;
    }
    .today .btn {
      margin-top: 4px;
    }
    .topic {
      margin: 0;
      font-size: 26px;
      font-weight: 600;
      letter-spacing: -0.02em;
      line-height: 1.2;
    }
    .topic .subj {
      display: block;
      margin-bottom: 4px;
      font-size: 14px;
      font-weight: 500;
      letter-spacing: 0;
      color: var(--mn-text-faint);
    }
    .unit-line {
      margin: 0;
      font-size: 15px;
      color: var(--mn-text-muted);
    }
    .center {
      text-align: center;
      padding: 2px 0;
    }
    a.plain {
      color: var(--mn-text);
      text-decoration: none;
    }
    .unit.small {
      font-size: 14px;
      color: var(--mn-text-faint);
    }
    .week {
      display: grid;
      grid-template-columns: repeat(var(--cols, 5), minmax(0, 1fr));
      gap: 6px;
      max-width: 420px;
      text-align: center;
      font-size: 12px;
      color: var(--mn-text-faint);
    }
    .week i {
      display: block;
      height: 6px;
      border-radius: 3px;
      margin-bottom: 6px;
      background: var(--mn-line);
    }
    .week .done i {
      background: var(--mn-highlight);
    }
    .week .partial i {
      background: color-mix(in srgb, var(--mn-highlight) 40%, var(--mn-surface-raised));
    }
  `,
})
export class Provas {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);

  protected readonly home = signal<Home | null>(null);
  protected readonly failure = signal<string | null>(null);
  protected readonly starting = signal(false);
  protected readonly plural = plural;

  protected readonly remaining = computed(() => {
    const h = this.home();
    return h ? Math.max(0, h.today.total - h.today.done) : 0;
  });
  protected readonly todayLabel = computed(() =>
    this.home()?.today.kind === 'diagnostic'
      ? 'Diagnóstico'
      : this.home()?.today.topic_name
        ? 'Para estudar hoje'
        : 'Sessão de hoje',
  );
  protected readonly courseLine = computed(() => {
    const c = this.home()?.goal.course;
    return c ? `${c.name} ${c.institution_short}` : 'sem curso escolhido';
  });

  constructor() {
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      this.home.set(await this.api.home());
    } catch (error) {
      if (error instanceof ApiError && error.detail === 'goal_missing') {
        void this.router.navigateByUrl('/provas/comecar', { replaceUrl: true });
        return;
      }
      this.failure.set('Não deu para carregar agora. Tente de novo em instantes.');
    }
  }

  /** A escala da régua: de 300 a 900, a faixa onde quase toda nota cai. */
  protected scale(value: number): number {
    return Math.max(0, Math.min(100, ((value - 300) / 600) * 100));
  }

  protected async start(kind?: string): Promise<void> {
    const h = this.home();
    if (!h || this.starting()) return;
    if (!kind && h.today.session_id && !h.today.finished) {
      void this.router.navigate(['/provas/sessao', h.today.session_id]);
      return;
    }
    await this.open(kind ?? h.today.kind);
  }

  protected extra(): Promise<void> {
    return this.open('daily');
  }

  private async open(kind: string): Promise<void> {
    this.starting.set(true);
    this.failure.set(null);
    try {
      const s = await this.api.startSession(kind);
      void this.router.navigate(['/provas/sessao', s.id]);
    } catch (error) {
      this.failure.set(
        error instanceof ApiError && error.detail === 'no_questions'
          ? 'Você já respondeu tudo o que tínhamos para isso. Novas questões chegam em breve.'
          : 'Não deu para montar a sessão agora. Tente de novo.',
      );
    } finally {
      this.starting.set(false);
    }
  }
}
