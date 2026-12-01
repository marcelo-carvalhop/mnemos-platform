import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { ApiError } from '../../core/api';
import { type ExamProfile, ProvasApi, type Readiness } from './provas-api';

/** "Treinar" leva para a escolha com o assunto já marcado: a pessoa decide
 * quantas questões e se as erradas entram. */
async function startTopic(_api: ProvasApi, router: Router, topic: string): Promise<string | null> {
  void router.navigate(['/provas/escolher'], { queryParams: { assunto: topic } });
  return null;
}

/** O raio-x do Enem: o que mais cai, o que sempre volta e como cobra. */
@Component({
  selector: 'app-provas-profile',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DecimalPipe],
  styleUrl: './provas.css',
  template: `
    <div class="stack">
      <a class="back" routerLink="/provas">‹ Provas</a>
      @if (p(); as p) {
        <div class="sec tight">
          <h1 class="t">Raio-x · {{ p.exam_name }}</h1>
          <p class="muted">
            {{ p.editions }} provas, de {{ p.first_year }} a {{ p.last_year }} ·
            {{ p.questions | number }} questões
          </p>
        </div>

        @if (p.pareto_topics) {
          <section class="tile pad sec tight">
            <p class="lead">{{ p.pareto_topics }} assuntos somam {{ p.pareto_share }}% da prova</p>
            <p class="sub small">
              Seu plano começa por eles.
              @if (p.pareto_mastered) {
                Você já domina {{ p.pareto_mastered }}.
              }
            </p>
          </section>
        }

        <section class="sec">
          <p class="eyebrow">Formato</p>
          <p class="sub">
            @if (p.exam === 'psum') {
              1ª fase com 40 questões de 5 alternativas nas 4 áreas do Enem. Os acertos valem por
              peso: Natureza 4, Linguagens 2, Humanas 1 e Matemática 1.
            } @else {
              180 questões de 5 alternativas, em 2 dias. A nota é pela TRI: acertar as fáceis com
              consistência vale mais que acertar difíceis no chute.
            }
          </p>
          <p class="muted">
            @if (p.exam === 'psum') {
              A 2ª fase (discursivas de Natureza e redação) fica fora do Mnemos por enquanto. As
              sessões completam com questões do Enem do mesmo assunto.
            } @else {
              A redação conta na média do Sisu, mas fica fora do Mnemos por enquanto.
            }
          </p>
        </section>

        @if (shares().length) {
          <section class="sec">
            <p class="eyebrow">
              {{ bySubject() ? 'Quanto cada matéria cai' : 'Quanto cada área cai' }}
            </p>
            <div class="tile bars">
              @for (s of shares(); track s.key) {
                <div class="bar">
                  <span>{{ s.name }}</span>
                  <i
                    [class.soft]="s.share < 6"
                    [style.width.%]="(s.share / maxSubject()) * 100"
                  ></i>
                  <b>{{ s.share | number: '1.0-0' }}%</b>
                </div>
              }
            </div>
          </section>
        }

        @if (p.returns.length) {
          <section class="sec">
            <p class="eyebrow">Sempre volta · últimas {{ p.window }} provas</p>
            <div class="tile rows">
              @for (t of p.returns; track t.topic) {
                <button type="button" class="row" (click)="train(t.topic)" [disabled]="busy()">
                  <span>
                    <b>{{ t.name }}</b>
                    <small>
                      {{ t.presence }} de {{ p.window }} · {{ t.subject }}
                      @if (t.accuracy !== null) {
                        · você acerta {{ t.accuracy * 100 | number: '1.0-0' }}%
                      }
                    </small>
                  </span>
                  <span class="tlink small">Treinar</span>
                </button>
              }
            </div>
          </section>
        }

        @if (p.formats.length) {
          <section class="sec">
            <p class="eyebrow">Como cobra</p>
            <div class="chips">
              @for (f of p.formats; track f.key) {
                <span class="chip">{{ f.name }} {{ f.share | number: '1.0-0' }}%</span>
              }
            </div>
          </section>
        }

        @if (p.rising.length || p.falling.length) {
          <section class="sec">
            <p class="eyebrow">Tendência · últimas 3 provas</p>
            <p class="sub small">
              @if (p.rising.length) {
                <span class="up">Subindo:</span> {{ names(p.rising) }}.<br />
              }
              @if (p.falling.length) {
                <span class="down">Caindo:</span> {{ names(p.falling) }}.
              }
            </p>
          </section>
        }

        @if (p.classified < p.questions) {
          <p class="muted tiny">
            {{ p.classified | number }} de {{ p.questions | number }} questões já têm assunto. Os
            números ficam mais precisos conforme o resto é classificado.
          </p>
        }
        @if (failure()) {
          <p class="error" role="alert">{{ failure() }}</p>
        }
      } @else if (failure()) {
        <p class="error" role="alert">{{ failure() }}</p>
      } @else {
        <p class="loading">Carregando…</p>
      }
    </div>
  `,
  styles: `
    .lead {
      margin: 0;
      font-size: 19px;
      font-weight: 600;
      line-height: 1.3;
    }
    .small {
      font-size: 14px;
    }
    .tiny {
      font-size: 12.5px;
    }
    .up {
      color: var(--mn-good);
      font-weight: 500;
    }
    .down {
      color: var(--mn-again);
      font-weight: 500;
    }
  `,
})
export class ProvasProfile {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);
  readonly treinar = input<string | undefined>();

  protected readonly p = signal<ExamProfile | null>(null);
  protected readonly failure = signal<string | null>(null);
  protected readonly busy = signal(false);
  /** Por matéria só depois que a maior parte das questões tem matéria; antes,
   * só Matemática e as línguas têm (a área já decide), e a lista mentiria. */
  protected readonly bySubject = computed(() => {
    const p = this.p();
    return !!p && p.classified >= p.questions / 2;
  });
  protected readonly shares = computed(() => {
    const p = this.p();
    if (!p) return [];
    return this.bySubject() ? p.subjects : p.areas;
  });
  protected readonly maxSubject = computed(() => Math.max(1, ...this.shares().map((s) => s.share)));

  constructor() {
    this.api.profile().then(
      (p) => this.p.set(p),
      () => this.failure.set('Não deu para carregar o raio-x agora.'),
    );
  }

  protected names(items: { name: string }[]): string {
    return items.map((i) => i.name).join(' e ');
  }

  protected async train(topic: string): Promise<void> {
    this.busy.set(true);
    this.failure.set(await startTopic(this.api, this.router, topic));
    this.busy.set(false);
  }
}

/** Quão perto da meta: nota estimada, por área, evolução e onde perde pontos. */
@Component({
  selector: 'app-provas-readiness',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DecimalPipe],
  styleUrl: './provas.css',
  template: `
    <div class="stack">
      <a class="back" routerLink="/provas">‹ Provas</a>
      @if (r(); as r) {
        <div class="sec tight">
          <h1 class="t">Quão perto você está</h1>
          @if (r.course; as c) {
            <p class="muted">
              {{ c.name }} · {{ c.institution_short }} ·
              {{
                r.method === 'points'
                  ? 'vestibular próprio (PSUM)'
                  : r.modality === 'cotas'
                    ? 'cotas'
                    : 'ampla concorrência'
              }}
            </p>
          }
        </div>

        <section class="tile pad sec">
          <p class="eyebrow">
            {{
              r.method === 'points'
                ? 'Pontos estimados na 1ª fase'
                : 'Média estimada com os pesos do Sisu'
            }}
          </p>
          @if (r.weighted !== null && r.method === 'points') {
            <p class="figure">
              <span class="n">{{ r.weighted }}</span>
              <span class="unit">de {{ r.max }} pontos, se a prova fosse hoje</span>
            </p>
            <p class="muted">
              Cerca de {{ r.hits }} de {{ r.hits_max }} acertos. Cada acerto vale o peso da área:
              Natureza 4, Linguagens 2, Humanas 1 e Matemática 1.
            </p>
          } @else if (r.weighted !== null) {
            <p class="figure">
              <span class="n">{{ r.weighted }}</span>
              <span class="unit">se a prova fosse hoje</span>
            </p>
          } @else {
            <p class="sub">Ainda sem nota: faltam respostas em alguma área (são 5 em cada).</p>
          }
          @if (points().length > 1) {
            <svg
              role="img"
              [attr.aria-label]="chartLabel()"
              viewBox="0 0 320 80"
              width="100%"
              height="80"
              preserveAspectRatio="none"
            >
              @if (r.cutoff) {
                <line x1="0" x2="320" [attr.y1]="y(r.cutoff)" [attr.y2]="y(r.cutoff)" class="cut" />
              }
              <polyline [attr.points]="points()" class="line" />
            </svg>
          }
          @if (r.cutoff) {
            <p class="muted">
              Corte de referência no último Sisu: {{ r.cutoff | number: '1.0-0' }}.
              @if (r.weighted !== null) {
                @if (r.weighted >= r.cutoff) {
                  Você está acima. Agora é manter.
                } @else {
                  Faltam cerca de {{ r.cutoff - r.weighted | number: '1.0-0' }} pontos.
                }
              }
            </p>
          }
          <p class="muted tiny">
            @if (r.method === 'points') {
              Estimativa pelo seu acerto em questões de provas anteriores. A Unit classifica pela
              nota padronizada, que depende de todos os candidatos; não publicamos meta.
            } @else {
              Estimativa pelo seu acerto em questões de provas anteriores, na escala do Enem. Não é
              a nota oficial da TRI.
            }
          </p>
        </section>

        <section class="sec">
          <p class="eyebrow">Por área</p>
          <div class="tile rows">
            @for (a of r.areas; track a.area) {
              <div class="row">
                <span class="rname">{{ a.name }}</span>
                @if (a.score !== null && a.max) {
                  <b>{{ a.score | number: '1.0-0' }} de {{ a.max }}</b>
                } @else if (a.score !== null) {
                  <b>{{ a.score }}</b>
                } @else {
                  <span class="muted tiny">{{ a.answered }} de 5 respostas</span>
                }
              </div>
            }
            @if (r.method !== 'points') {
              <a class="row" routerLink="/provas/ajustes">
                <span
                  ><span class="rname">Redação</span
                  ><small>Não corrigimos. Sua estimativa entra na média.</small></span
                >
                <span class="tlink small">{{
                  r.essay_estimate !== null ? r.essay_estimate + ' · editar' : 'Informar'
                }}</span>
              </a>
            }
          </div>
        </section>

        @if (r.seconds_per_question) {
          <section class="tile pad sec tight">
            <p class="muted tiny">Tempo por questão</p>
            <p class="score">{{ minSec(r.seconds_per_question) }}</p>
            <p class="muted tiny">Na prova, dá cerca de 3 min por questão.</p>
          </section>
        }

        @if (r.losses.length) {
          <section class="sec">
            <p class="eyebrow">Onde você perde mais pontos</p>
            <div class="tile rows">
              @for (l of r.losses; track l.topic) {
                <button type="button" class="row" (click)="train(l.topic)" [disabled]="busy()">
                  <span>
                    <b>{{ l.name }}</b>
                    <small
                      >{{ l.presence }} das últimas provas · você acerta
                      {{ l.accuracy * 100 | number: '1.0-0' }}%</small
                    >
                  </span>
                  <span class="tlink small">Treinar</span>
                </button>
              }
            </div>
            <p class="muted tiny">
              Quanto o assunto cai × quanto você erra. É isso que decide a ordem do plano.
            </p>
          </section>
        }
        @if (failure()) {
          <p class="error" role="alert">{{ failure() }}</p>
        }
      } @else if (failure()) {
        <p class="error" role="alert">{{ failure() }}</p>
      } @else {
        <p class="loading">Carregando…</p>
      }
    </div>
  `,
  styles: `
    .tiny {
      font-size: 12.5px;
    }
    .small {
      font-size: 14px;
    }
    .rname {
      font-size: 15px;
    }
    .score {
      margin: 0;
      font-size: 22px;
    }
    .line {
      fill: none;
      stroke: var(--mn-highlight);
      stroke-width: 2;
      stroke-linejoin: round;
      stroke-linecap: round;
      vector-effect: non-scaling-stroke;
    }
    .cut {
      stroke: var(--mn-deco);
      stroke-dasharray: 4 4;
      vector-effect: non-scaling-stroke;
    }
  `,
})
export class ProvasReadiness {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);

  protected readonly r = signal<Readiness | null>(null);
  protected readonly failure = signal<string | null>(null);
  protected readonly busy = signal(false);

  private readonly range = computed(() => {
    const r = this.r();
    const values = [...(r?.series ?? []).map((p) => p.value), ...(r?.cutoff ? [r.cutoff] : [])];
    const points = r?.method === 'points';
    const lo = points ? 0 : Math.min(...values, 900) - 20;
    const hi = points ? (r?.max ?? 106) : Math.max(...values, 300) + 20;
    return { lo, hi };
  });
  protected readonly points = computed(() => {
    const s = this.r()?.series ?? [];
    if (s.length < 2) return '';
    return s
      .map((p, i) => `${Math.round((i / (s.length - 1)) * 320)},${this.y(p.value)}`)
      .join(' ');
  });
  protected readonly chartLabel = computed(() => {
    const s = this.r()?.series ?? [];
    return s.length ? `De ${s[0].value} para ${s[s.length - 1].value} nas últimas semanas` : '';
  });

  constructor() {
    this.api.readiness().then(
      (r) => this.r.set(r),
      (error) => {
        if (error instanceof ApiError && error.detail === 'goal_missing') {
          void this.router.navigateByUrl('/provas/comecar');
          return;
        }
        this.failure.set('Não deu para carregar agora.');
      },
    );
  }

  protected y(value: number): number {
    const { lo, hi } = this.range();
    return Math.round(76 - ((value - lo) / Math.max(1, hi - lo)) * 70);
  }

  protected minSec(seconds: number): string {
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return m ? `${m} min ${String(s).padStart(2, '0')} s` : `${s} s`;
  }

  protected async train(topic: string): Promise<void> {
    this.busy.set(true);
    this.failure.set(await startTopic(this.api, this.router, topic));
    this.busy.set(false);
  }
}
