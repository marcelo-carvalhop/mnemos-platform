import { DecimalPipe, TitleCasePipe } from '@angular/common';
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
import {
  AREA_NAMES,
  AREA_ORDER,
  type Area,
  type Course,
  DAY_LETTERS,
  DAY_NAMES,
  type GoalIn,
  type Level,
  type Plan,
  ProvasApi,
  type StartMode,
  daysText,
  plural,
} from './provas-api';

type Step = 1 | 2 | 3 | 'building' | 'plan';

const HOURS = [3, 6, 10, 15];
const HOURS_HINT: Record<number, string> = {
  3: 'Cerca de 25 questões por semana. O plano vai priorizar bem.',
  6: 'Cerca de 50 questões por semana, mais a revisão dos seus cards.',
  10: 'Cerca de 85 questões e um simulado por mês.',
  15: 'Ritmo de cursinho: 130 questões e um simulado a cada 15 dias.',
};
const MIN_BUILD_MS = 3800;

/**
 * Configuração do módulo em três passos (objetivo, rotina, ponto de partida),
 * a tela "Montando seu plano" e o plano pronto. Também é por aqui que os
 * Ajustes mudam o objetivo ou a rotina: `passo` abre direto no passo, e
 * `voltar=ajustes` devolve para lá ao salvar.
 */
@Component({
  selector: 'app-provas-setup',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DecimalPipe, TitleCasePipe],
  styleUrl: './provas.css',
  template: `
    @switch (step()) {
      @case (1) {
        <div class="stack">
          <div class="steps" aria-label="Passo 1 de 3">
            <span class="on"></span><span></span><span></span>
          </div>
          <div class="sec tight">
            <p class="eyebrow">Passo 1 de 3 · objetivo</p>
            <h1 class="t">Que curso você quer?</h1>
            <p class="sub">
              Digite o curso e a universidade, do seu jeito. Vale pelo Enem (Sisu) ou por vestibular
              próprio, como o da Unit.
            </p>
          </div>

          <section class="sec">
            <label class="sr" for="q1">Curso e universidade</label>
            <input
              id="q1"
              class="field"
              type="search"
              autocomplete="off"
              placeholder="Ex.: Engenharia Civil UFMG"
              [value]="query()"
              (input)="search($any($event.target).value, 'first')"
            />
            @if (course(); as c) {
              <div class="tile pad picked">
                <p class="muted tiny">
                  {{
                    c.admission === 'sisu' ? '1ª opção no Sisu' : '1ª opção · vestibular próprio'
                  }}
                </p>
                <p class="cname">{{ c.name }} · {{ c.institution_short }}</p>
                <p class="muted">
                  {{ c.campus | titlecase }} · {{ c.city }} · {{ c.shift }}
                  @if (cutoffOf(c); as cut) {
                    <br />Nota de corte no Sisu {{ c.sisu_year }}: {{ cut | number: '1.0-2' }}
                  }
                </p>
                @if (c.admission_note) {
                  <p class="note">{{ c.admission_note }}</p>
                }
                <button type="button" class="tlink small" (click)="clearCourse()">Trocar</button>
              </div>
            } @else {
              @if (results().length) {
                <div class="tile rows" role="listbox" aria-label="Cursos encontrados">
                  @for (c of results(); track c.id) {
                    <button type="button" class="row" role="option" (click)="pick(c, 'first')">
                      <span>
                        <b>{{ c.name }} · {{ c.institution_short }}</b>
                        <small
                          >{{ c.city }}/{{ c.state }} · {{ c.degree }} · {{ c.shift
                          }}{{ c.admission === 'sisu' ? '' : ' · vestibular próprio' }}</small
                        >
                      </span>
                      <span class="chev" aria-hidden="true">›</span>
                    </button>
                  }
                </div>
              } @else if (searched() && query().length >= 3) {
                <p class="muted">
                  Nada encontrado. Tente o nome do curso e a sigla da universidade, como "Medicina
                  UFRJ".
                </p>
              }
            }
          </section>

          @if (course()) {
            <section class="sec">
              <h2 class="t">
                {{ psum() ? 'Outra opção' : '2ª opção no Sisu' }}
                <span class="muted inline">· opcional</span>
              </h2>
              @if (psum()) {
                <p class="muted">Quem faz o PSUM costuma tentar também a UFS pelo Sisu.</p>
              }
              @if (second(); as c) {
                <div class="tile pad picked">
                  <p class="cname">{{ c.name }} · {{ c.institution_short }}</p>
                  <p class="muted">{{ c.city }} · {{ c.shift }}</p>
                  <button type="button" class="tlink small" (click)="second.set(null)">
                    Tirar
                  </button>
                </div>
              } @else {
                <input
                  class="field"
                  type="search"
                  autocomplete="off"
                  placeholder="Outro curso ou universidade"
                  [value]="query2()"
                  (input)="search($any($event.target).value, 'second')"
                  aria-label="Segunda opção"
                />
                @if (results2().length) {
                  <div class="tile rows" role="listbox" aria-label="Cursos para a 2ª opção">
                    @for (c of results2(); track c.id) {
                      <button type="button" class="row" role="option" (click)="pick(c, 'second')">
                        <span>
                          <b>{{ c.name }} · {{ c.institution_short }}</b>
                          <small>{{ c.city }}/{{ c.state }} · {{ c.shift }}</small>
                        </span>
                        <span class="chev" aria-hidden="true">›</span>
                      </button>
                    }
                  </div>
                }
              }
            </section>

            @if (course()?.admission === 'sisu') {
              <section class="sec">
                <h2 class="t">Vai concorrer por</h2>
                <div class="pills">
                  <button
                    type="button"
                    class="pill"
                    [attr.aria-pressed]="modality() === 'ampla'"
                    (click)="modality.set('ampla')"
                  >
                    Ampla concorrência
                  </button>
                  <button
                    type="button"
                    class="pill"
                    [attr.aria-pressed]="modality() === 'cotas'"
                    (click)="modality.set('cotas')"
                  >
                    Cotas
                  </button>
                </div>
                <p class="muted">
                  Só muda a nota de corte que usamos como meta. Dá para trocar depois.
                </p>
              </section>
            }
          }

          <p class="muted small">Fuvest, Unicamp e concursos chegam depois.</p>
          <div class="foot">
            <button type="button" class="btn" [disabled]="!course()" (click)="next(2)">
              Continuar
            </button>
          </div>
        </div>
      }

      @case (2) {
        <div class="stack">
          <div class="steps" aria-label="Passo 2 de 3">
            <span class="on"></span><span class="on"></span><span></span>
          </div>
          <div class="sec tight">
            <button type="button" class="back" (click)="step.set(1)">‹ Objetivo</button>
            <p class="eyebrow">Passo 2 de 3 · rotina</p>
            <h1 class="t">Como é a sua semana?</h1>
          </div>
          <section class="sec">
            <h2 class="t">Quanto tempo por semana?</h2>
            <div class="pills">
              @for (h of hoursOptions; track h) {
                <button
                  type="button"
                  class="pill"
                  [attr.aria-pressed]="hours() === h"
                  (click)="hours.set(h)"
                >
                  {{ h === 15 ? '15 h ou mais' : h + ' h' }}
                </button>
              }
            </div>
            <p class="muted">{{ hoursHint() }}</p>
          </section>
          <section class="sec">
            <h2 class="t">Em quais dias?</h2>
            <div class="days">
              @for (d of dayIndexes; track d) {
                <button
                  type="button"
                  [attr.aria-pressed]="days().includes(d)"
                  [attr.aria-label]="dayNames[d]"
                  (click)="toggleDay(d)"
                >
                  {{ dayLetters[d] }}
                </button>
              }
            </div>
          </section>
          <section class="sec">
            <h2 class="t">Língua estrangeira na prova</h2>
            <div class="pills">
              <button
                type="button"
                class="pill"
                [attr.aria-pressed]="language() === 'ingles'"
                (click)="language.set('ingles')"
              >
                Inglês
              </button>
              <button
                type="button"
                class="pill"
                [attr.aria-pressed]="language() === 'espanhol'"
                (click)="language.set('espanhol')"
              >
                Espanhol
              </button>
            </div>
          </section>
          <section class="sec">
            <h2 class="t">{{ psum() ? 'Já fez o vestibular da Unit?' : 'Já fez o Enem?' }}</h2>
            <div class="pills">
              <button
                type="button"
                class="pill"
                [attr.aria-pressed]="!before()"
                (click)="before.set(false)"
              >
                Ainda não
              </button>
              <button
                type="button"
                class="pill"
                [attr.aria-pressed]="before()"
                (click)="before.set(true)"
              >
                Já fiz
              </button>
            </div>
            @if (before()) {
              <label class="sec tight label">
                {{
                  psum()
                    ? 'Seus acertos na 1ª fase da última vez, de 40 (opcional)'
                    : 'Sua média da última vez (opcional)'
                }}
                <input
                  class="field narrow"
                  type="text"
                  inputmode="numeric"
                  [placeholder]="psum() ? 'Ex.: 28' : 'Ex.: 640'"
                  [value]="priorText()"
                  (input)="priorText.set($any($event.target).value)"
                />
              </label>
            }
          </section>
          <div class="foot">
            <button type="button" class="btn" [disabled]="!days().length" (click)="next(3)">
              Continuar
            </button>
          </div>
        </div>
      }

      @case (3) {
        <div class="stack">
          <div class="steps" aria-label="Passo 3 de 3">
            <span class="on"></span><span class="on"></span><span class="on"></span>
          </div>
          <div class="sec tight">
            <button type="button" class="back" (click)="step.set(2)">‹ Rotina</button>
            <p class="eyebrow">Passo 3 de 3 · ponto de partida</p>
            <h1 class="t">Por onde a gente começa?</h1>
            <p class="sub">Para não te dar questão fácil demais nem difícil demais.</p>
          </div>
          <div class="opts" role="radiogroup" aria-label="Ponto de partida">
            <button
              type="button"
              class="opt"
              role="radio"
              [attr.aria-checked]="mode() === 'diagnostic'"
              (click)="mode.set('diagnostic')"
            >
              <b>Diagnóstico rápido <span class="tag-good">recomendado</span></b>
              <span>{{
                psum()
                  ? '12 questões das provas da Unit, com mais de Natureza, como no PSUM. Cerca de 20 minutos, logo depois do plano.'
                  : '12 questões de provas anteriores, cerca de 15 minutos. Feito logo depois do plano.'
              }}</span>
            </button>
            <button
              type="button"
              class="opt"
              role="radio"
              [attr.aria-checked]="mode() === 'self'"
              (click)="mode.set('self')"
            >
              <b>Eu digo meu nível</b>
              <span>Mais rápido, menos preciso.</span>
            </button>
            <button
              type="button"
              class="opt"
              role="radio"
              [attr.aria-checked]="mode() === 'basic'"
              (click)="mode.set('basic')"
            >
              <b>Começar do básico</b>
              <span>O plano se ajusta sozinho conforme você responde.</span>
            </button>
          </div>
          @if (mode() === 'self') {
            <div class="tile rows">
              @for (a of areas; track a) {
                <div class="row">
                  <span class="aname">{{ areaNames[a] }}</span>
                  <span class="seg">
                    @for (l of levels; track l) {
                      <button
                        type="button"
                        [attr.aria-pressed]="levelOf(a) === l"
                        (click)="setLevel(a, l)"
                      >
                        {{ levelNames[l] }}
                      </button>
                    }
                  </span>
                </div>
              }
            </div>
          }
          @if (failure()) {
            <p class="error" role="alert">{{ failure() }}</p>
          }
          <div class="foot">
            <button type="button" class="btn" (click)="build()">
              {{ returnTo() ? 'Salvar' : 'Montar meu plano' }}
            </button>
          </div>
        </div>
      }

      @case ('building') {
        <div class="stack building">
          <div class="sec">
            <h1 class="t">Montando seu plano de estudos</h1>
            <div class="progress" aria-hidden="true"><span></span></div>
          </div>
          <ol class="build" aria-live="polite">
            @for (s of buildSteps(); track s.title; let i = $index) {
              <li [style.animation-delay.s]="0.3 + i * 0.7">
                @if (i < buildSteps().length - 1) {
                  <span class="ok" aria-hidden="true">✓</span>
                } @else {
                  <span class="spin" aria-hidden="true"></span>
                }
                <span
                  ><b>{{ s.title }}</b
                  ><small>{{ s.note }}</small></span
                >
              </li>
            }
          </ol>
        </div>
      }

      @case ('plan') {
        @if (plan(); as p) {
          <div class="stack">
            <div class="sec tight">
              <p class="eyebrow">Seu plano está pronto</p>
              <h1 class="t">
                {{ plural(p.days_left, 'dia', 'dias') }} até {{ psum() ? 'o PSUM' : 'o Enem' }}
              </h1>
              <p class="sub">
                {{ metaLine(p.cutoff) }}
                @if (p.exam_date_estimated) {
                  <span class="muted">Data prevista; atualizamos quando sair o edital.</span>
                }
              </p>
            </div>
            <section class="tile pad trio">
              <div>
                <p class="big">{{ p.weekly_questions }}</p>
                <p class="muted tiny">questões por semana</p>
              </div>
              <div>
                <p class="big">~{{ p.minutes_per_day }}</p>
                <p class="muted tiny">min por dia, {{ daysText(p.study_days) }}</p>
              </div>
              <div>
                <p class="big">{{ p.simulados_per_month }}</p>
                <p class="muted tiny">
                  {{ p.simulados_per_month === 1 ? 'simulado por mês' : 'simulados por mês' }}
                </p>
              </div>
            </section>
            <section class="sec">
              <div class="between">
                <p class="eyebrow">Onde vai seu tempo</p>
                <a class="tlink small" routerLink="/provas/pesos">Ajustar</a>
              </div>
              <div class="tile bars">
                @for (s of topSubjects(); track s.subject) {
                  <div class="bar">
                    <span>{{ s.name }}</span>
                    <i [style.width.%]="(s.share / maxShare()) * 100"></i>
                    <b>{{ s.share | number: '1.0-0' }}%</b>
                  </div>
                }
              </div>
              <p class="muted">
                {{
                  psum()
                    ? 'Junta quanto cada matéria cai no PSUM, os pesos da 1ª fase (Natureza vale 4) e o seu ponto de partida.'
                    : 'Junta quanto cada matéria cai no Enem, os pesos do curso no Sisu e o seu ponto de partida.'
                }}
              </p>
            </section>
            @if (p.focus.length) {
              <section class="sec">
                <p class="eyebrow">Por onde começar</p>
                <div class="tile rows">
                  @if (mode() === 'diagnostic') {
                    <div class="row num">
                      <span class="mono n">1</span
                      ><span><b>Diagnóstico</b><small>12 questões para calibrar</small></span>
                    </div>
                  }
                  @for (f of p.focus; track f.topic; let i = $index) {
                    <div class="row num">
                      <span class="mono n">{{ i + (mode() === 'diagnostic' ? 2 : 1) }}</span>
                      <span
                        ><b>{{ f.name }}</b
                        ><small>{{ f.why }}</small></span
                      >
                    </div>
                  }
                </div>
              </section>
            }
            @if (failure()) {
              <p class="error" role="alert">{{ failure() }}</p>
            }
            <div class="foot">
              <button type="button" class="btn" (click)="begin()" [disabled]="starting()">
                {{
                  starting()
                    ? 'Montando…'
                    : mode() === 'diagnostic'
                      ? 'Fazer o diagnóstico'
                      : 'Começar a primeira sessão'
                }}
              </button>
              <a class="tlink center" routerLink="/provas/raio-x">Antes, ver o raio-x da prova</a>
            </div>
          </div>
        }
      }
    }
  `,
  styles: `
    .sr {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
    }
    .picked {
      display: flex;
      flex-direction: column;
      gap: 6px;
      align-items: flex-start;
    }
    .note {
      margin: 4px 0 2px;
      padding: 10px 12px;
      border-radius: 10px;
      background: var(--mn-surface-sunken);
      font-size: 13.5px;
      line-height: 1.5;
      color: var(--mn-text-muted);
    }
    .cname {
      margin: 0;
      font-size: 17px;
      font-weight: 600;
    }
    .tiny {
      font-size: 12.5px;
    }
    .small {
      font-size: 13.5px;
    }
    .inline {
      font-size: 14px;
      font-weight: 400;
    }
    .label {
      font-size: 13.5px;
      color: var(--mn-text-muted);
    }
    .narrow {
      max-width: 220px;
    }
    .aname {
      font-size: 15px;
    }
    .seg {
      display: inline-grid;
      grid-template-columns: repeat(3, auto);
      gap: 2px;
      padding: 3px;
      border-radius: 999px;
      background: var(--mn-surface-sunken);
    }
    .seg button {
      min-height: 32px;
      padding: 0 11px;
      border: 0;
      border-radius: 999px;
      background: transparent;
      color: var(--mn-text-faint);
      font: inherit;
      font-size: 12.5px;
      cursor: pointer;
    }
    .seg button[aria-pressed='true'] {
      background: var(--mn-surface-raised);
      color: var(--mn-text);
      font-weight: 600;
      box-shadow: 0 1px 2px rgba(15, 28, 61, 0.1);
    }
    .between {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
    }
    .trio {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
    }
    .big {
      margin: 0;
      font-size: 28px;
      letter-spacing: -0.03em;
    }
    .row.num .n {
      font-size: 12px;
      color: var(--mn-text-faint);
    }
    .center {
      text-align: center;
      padding: 4px 0;
    }
    .building {
      padding-top: 24px;
      max-width: 520px;
    }
    .progress {
      height: 3px;
      border-radius: 3px;
      background: var(--mn-line);
      overflow: hidden;
    }
    .progress span {
      display: block;
      height: 3px;
      width: 0;
      background: var(--mn-highlight);
      animation: fill 3.6s ease-out 0.2s both;
    }
    .build {
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 20px;
    }
    .build li {
      display: grid;
      grid-template-columns: 24px minmax(0, 1fr);
      gap: 14px;
      align-items: start;
      opacity: 0;
      animation: rise 0.45s ease both;
    }
    .build b {
      display: block;
      font-size: 15.5px;
      font-weight: 500;
    }
    .build small {
      display: block;
      margin-top: 3px;
      font-family: var(--mn-font-mono);
      font-size: 12px;
      color: var(--mn-text-faint);
    }
    .ok {
      width: 24px;
      height: 24px;
      border-radius: 999px;
      display: grid;
      place-items: center;
      font-size: 12px;
      background: color-mix(in srgb, var(--mn-highlight) 13%, var(--mn-surface-raised));
      color: var(--mn-highlight);
    }
    .spin {
      width: 24px;
      height: 24px;
      border-radius: 999px;
      border: 2px solid var(--mn-line);
      border-top-color: var(--mn-highlight);
      box-sizing: border-box;
      animation: spin 0.8s linear infinite;
    }
    @keyframes rise {
      from {
        opacity: 0;
        transform: translateY(6px);
      }
      to {
        opacity: 1;
        transform: none;
      }
    }
    @keyframes fill {
      to {
        width: 100%;
      }
    }
    @keyframes spin {
      to {
        transform: rotate(360deg);
      }
    }
    @media (prefers-reduced-motion: reduce) {
      .build li,
      .progress span {
        animation-duration: 0.01s;
      }
    }
  `,
})
export class ProvasSetup {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);

  /** Query params: `passo` (1–3) e `voltar` ("ajustes"). */
  readonly passo = input<string | undefined>();
  readonly voltar = input<string | undefined>();

  protected readonly step = signal<Step>(1);
  protected readonly query = signal('');
  protected readonly query2 = signal('');
  protected readonly results = signal<Course[]>([]);
  protected readonly results2 = signal<Course[]>([]);
  protected readonly searched = signal(false);
  protected readonly course = signal<Course | null>(null);
  protected readonly second = signal<Course | null>(null);
  protected readonly modality = signal<'ampla' | 'cotas'>('ampla');
  protected readonly hours = signal(6);
  protected readonly days = signal<number[]>([0, 1, 2, 3, 4]);
  protected readonly language = signal<'ingles' | 'espanhol'>('ingles');
  protected readonly before = signal(false);
  protected readonly priorText = signal('');
  protected readonly mode = signal<StartMode>('diagnostic');
  protected readonly selfLevels = signal<Partial<Record<Area, Level>>>({});
  protected readonly plan = signal<Plan | null>(null);
  protected readonly failure = signal<string | null>(null);
  protected readonly starting = signal(false);
  protected readonly returnTo = computed(() => this.voltar() === 'ajustes');

  protected readonly hoursOptions = HOURS;
  protected readonly dayIndexes = [0, 1, 2, 3, 4, 5, 6];
  protected readonly dayLetters = DAY_LETTERS;
  protected readonly dayNames = DAY_NAMES;
  protected readonly areas = AREA_ORDER;
  protected readonly areaNames = AREA_NAMES;
  protected readonly levels: Level[] = ['fraco', 'ok', 'forte'];
  protected readonly levelNames: Record<Level, string> = {
    fraco: 'Fraco',
    ok: 'Ok',
    forte: 'Forte',
  };
  protected readonly plural = plural;
  protected readonly daysText = daysText;

  /** Curso com vestibular próprio (hoje, a Unit): os textos falam do PSUM. */
  protected readonly psum = computed(() => this.course()?.admission === 'vestibular');
  protected readonly hoursHint = computed(() => HOURS_HINT[this.hours()] ?? '');
  protected readonly topSubjects = computed(() => (this.plan()?.subjects ?? []).slice(0, 8));
  protected readonly maxShare = computed(() =>
    Math.max(1, ...(this.plan()?.subjects ?? []).map((s) => s.share)),
  );
  protected readonly buildSteps = computed(() => {
    const c = this.course();
    const read = this.psum()
      ? [
          {
            title: 'Lendo as provas de Medicina da Unit, de 2023 a 2026',
            note: '200 questões · banca COMPESE',
          },
          { title: 'Completando com as provas do Enem', note: 'mesmos assuntos, 2009 a 2023' },
          {
            title: 'Aplicando os pesos da 1ª fase do PSUM',
            note: 'Natureza 4 · Linguagens 2 · Humanas 1 · Matemática 1',
          },
        ]
      : [
          { title: 'Lendo as provas do Enem de 2009 a 2023', note: 'cerca de 2.700 questões' },
          { title: 'Separando por assunto e jeito de cobrar', note: '85 assuntos · 6 formatos' },
          {
            title: c
              ? `Aplicando os pesos de ${c.name} na ${c.institution_short}`
              : 'Aplicando os pesos do seu curso',
            note: 'pesos do curso no Sisu',
          },
        ];
    return [
      ...read,
      { title: `Cabendo em ${this.hours()} h por semana`, note: daysText(this.days()) },
      {
        title: 'Escolhendo suas primeiras questões',
        note: this.mode() === 'diagnostic' ? 'diagnóstico de 12' : 'sessão do dia',
      },
    ];
  });

  private timers: Partial<Record<'first' | 'second', ReturnType<typeof setTimeout>>> = {};
  private seq = 0;

  constructor() {
    void this.prefill();
    effect(() => {
      const p = Number(this.passo());
      if (p >= 1 && p <= 3) untracked(() => this.step.set(p as 1 | 2 | 3));
    });
  }

  /** Quem já tem objetivo e volta aqui (pelos Ajustes) encontra tudo preenchido. */
  private async prefill(): Promise<void> {
    try {
      const g = await this.api.goal();
      this.course.set(g.course);
      this.second.set(g.second_course);
      this.modality.set(g.modality);
      this.hours.set(HOURS.includes(g.hours_per_week) ? g.hours_per_week : 6);
      this.days.set(g.days);
      this.language.set(g.language);
      this.before.set(g.prior_score !== null);
      this.priorText.set(g.prior_score !== null ? String(g.prior_score) : '');
      this.mode.set(g.start_mode);
      this.selfLevels.set(g.self_levels);
    } catch {
      // Sem objetivo: é a primeira vez, os padrões valem.
    }
  }

  protected search(text: string, which: 'first' | 'second'): void {
    (which === 'first' ? this.query : this.query2).set(text);
    clearTimeout(this.timers[which]);
    const q = text.trim();
    if (q.length < 3) {
      (which === 'first' ? this.results : this.results2).set([]);
      return;
    }
    this.timers[which] = setTimeout(async () => {
      const mine = ++this.seq;
      try {
        const { courses } = await this.api.courses(q);
        if (mine !== this.seq) return;
        (which === 'first' ? this.results : this.results2).set(courses);
        this.searched.set(true);
      } catch {
        this.searched.set(true);
      }
    }, 280);
  }

  protected pick(c: Course, which: 'first' | 'second'): void {
    if (which === 'first') {
      this.course.set(c);
      this.results.set([]);
    } else {
      this.second.set(c);
      this.results2.set([]);
      this.query2.set('');
    }
  }

  protected clearCourse(): void {
    this.course.set(null);
    this.query.set('');
    this.searched.set(false);
  }

  protected metaLine(cutoff: number | null): string {
    const c = this.course();
    if (!c) return '';
    const cut = cutoff ? `, corte de referência perto de ${Math.round(cutoff)}` : '';
    return `Meta: ${c.name} na ${c.institution_short}${cut}.`;
  }

  protected cutoffOf(c: Course): number | null {
    return c.cutoffs[this.modality()] ?? c.cutoffs['ampla'] ?? null;
  }

  protected toggleDay(d: number): void {
    this.days.update((list) =>
      list.includes(d) ? list.filter((x) => x !== d) : [...list, d].sort(),
    );
  }

  protected levelOf(a: Area): Level {
    return this.selfLevels()[a] ?? 'ok';
  }

  protected setLevel(a: Area, l: Level): void {
    this.selfLevels.update((v) => ({ ...v, [a]: l }));
  }

  protected next(step: 2 | 3): void {
    this.step.set(step);
    window.scrollTo({ top: 0 });
  }

  private body(): GoalIn {
    const prior = Number(this.priorText().replace(',', '.'));
    return {
      course_id: this.course()?.id ?? null,
      second_course_id: this.second()?.id ?? null,
      modality: this.modality(),
      hours_per_week: this.hours(),
      days: this.days(),
      language: this.language(),
      prior_score: this.before() && prior > 0 && prior <= 1000 ? prior : null,
      start_mode: this.mode(),
      self_levels: this.mode() === 'self' ? this.selfLevels() : {},
    };
  }

  protected async build(): Promise<void> {
    this.failure.set(null);
    if (this.returnTo()) {
      try {
        await this.api.patchGoal(this.body());
        void this.router.navigateByUrl('/provas/ajustes');
      } catch {
        this.failure.set('Não deu para salvar agora. Tente de novo.');
      }
      return;
    }
    this.step.set('building');
    window.scrollTo({ top: 0 });
    const started = Date.now();
    try {
      await this.api.saveGoal(this.body());
      const plan = await this.api.plan();
      const wait = MIN_BUILD_MS - (Date.now() - started);
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
      this.plan.set(plan);
      this.step.set('plan');
    } catch (error) {
      this.step.set(3);
      this.failure.set(
        error instanceof ApiError && error.detail === 'unknown_course'
          ? 'Esse curso não está mais no catálogo. Escolha de novo no passo 1.'
          : 'Não deu para montar o plano agora. Tente de novo.',
      );
    }
  }

  protected async begin(): Promise<void> {
    this.starting.set(true);
    this.failure.set(null);
    try {
      const s = await this.api.startSession(this.mode() === 'diagnostic' ? 'diagnostic' : 'daily');
      void this.router.navigate(['/provas/sessao', s.id]);
    } catch {
      this.failure.set('Não deu para montar a sessão agora. Tente de novo.');
      this.starting.set(false);
    }
  }
}
