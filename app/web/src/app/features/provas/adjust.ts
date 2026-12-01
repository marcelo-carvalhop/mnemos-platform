import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { ApiError } from '../../core/api';
import { type Goal, type Plan, ProvasApi, type SubjectWeight, daysText } from './provas-api';

const STEP = 0.25;

/**
 * Ajustar pesos: − e + em cada matéria, a marca do sugerido e como fica a
 * próxima semana. Guarda multiplicadores, não porcentagens: o sugerido muda
 * com o desempenho, e o ajuste da pessoa continua valendo por cima dele.
 */
@Component({
  selector: 'app-provas-weights',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DecimalPipe],
  styleUrl: './provas.css',
  template: `
    <div class="stack">
      <a class="back" routerLink="/provas/ajustes">‹ Ajustes</a>
      <div class="sec tight">
        <h1 class="t">Ajustar pesos</h1>
        <p class="sub">
          Mude quanto cada matéria aparece nas suas questões. O raio-x continua mostrando o que a
          prova cobra.
        </p>
      </div>
      <p class="legend"><i aria-hidden="true"></i>marca o peso sugerido</p>
      @if (rows().length) {
        <div class="tile rows">
          @for (r of rows(); track r.subject) {
            <div class="wrow">
              <span>
                <span class="name"
                  >{{ r.name }} <span class="pct">{{ r.share | number: '1.0-0' }}%</span></span
                >
                <span [class]="r.delta === 0 ? 'delta' : 'delta moved'">
                  @if (r.delta === 0) {
                    como sugerido
                  } @else if (r.delta > 0) {
                    +{{ r.delta }} acima do sugerido
                  } @else {
                    {{ r.delta }} abaixo do sugerido
                  }
                </span>
              </span>
              <span class="steppers">
                <button
                  type="button"
                  [attr.aria-label]="'Menos ' + r.name"
                  (click)="bump(r.subject, -1)"
                >
                  −
                </button>
                <button
                  type="button"
                  [attr.aria-label]="'Mais ' + r.name"
                  (click)="bump(r.subject, 1)"
                >
                  +
                </button>
              </span>
              <span class="trk" aria-hidden="true">
                <i [style.width.%]="(r.share / scale()) * 100"></i>
                <u [style.left.%]="(r.suggested / scale()) * 100"></u>
              </span>
            </div>
          }
        </div>
      } @else if (!failure()) {
        <p class="loading">Carregando…</p>
      }
      @if (failure()) {
        <p class="error" role="alert">{{ failure() }}</p>
      }
      <div class="foot">
        <p class="muted small"><b class="strong">Próxima semana:</b> {{ week() }}</p>
        <div class="two">
          <button type="button" class="tlink" (click)="reset()">Voltar ao sugerido</button>
          <button type="button" class="btn" (click)="save()" [disabled]="saving()">
            {{ saving() ? 'Salvando…' : 'Salvar' }}
          </button>
        </div>
      </div>
    </div>
  `,
  styles: `
    .legend {
      margin: 0;
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 12.5px;
      color: var(--mn-text-faint);
    }
    .legend i {
      width: 2px;
      height: 14px;
      border-radius: 1px;
      background: var(--mn-text-muted);
    }
    .wrow {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 10px 12px;
      align-items: center;
      padding: 14px 16px;
    }
    .name {
      display: block;
      font-size: 15px;
      font-weight: 500;
    }
    .pct {
      font-weight: 400;
      color: var(--mn-text-muted);
    }
    .delta {
      display: block;
      margin-top: 2px;
      font-size: 12.5px;
      color: var(--mn-text-quiet);
    }
    .delta.moved {
      color: var(--mn-highlight);
      font-weight: 500;
    }
    .steppers {
      display: flex;
      gap: 6px;
    }
    .steppers button {
      width: 36px;
      height: 36px;
      border-radius: 999px;
      border: 1px solid var(--mn-line);
      background: var(--mn-surface-raised);
      color: var(--mn-text-muted);
      font: inherit;
      font-size: 18px;
      cursor: pointer;
    }
    .trk {
      grid-column: 1 / -1;
      position: relative;
      height: 4px;
      border-radius: 3px;
      background: var(--mn-surface-sunken);
    }
    .trk i {
      position: absolute;
      left: 0;
      top: 0;
      height: 4px;
      border-radius: 3px;
      background: var(--mn-highlight);
      max-width: 100%;
    }
    .trk u {
      position: absolute;
      top: -4px;
      width: 2px;
      height: 12px;
      border-radius: 1px;
      background: var(--mn-text-muted);
      margin-left: -1px;
    }
    .small {
      font-size: 13px;
    }
    .strong {
      font-weight: 600;
      color: var(--mn-text);
    }
    .two {
      display: grid;
      grid-template-columns: auto minmax(0, 1fr);
      gap: 12px;
      align-items: center;
    }
    .two .tlink {
      padding: 0 8px;
    }
  `,
})
export class ProvasWeights {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);

  private readonly base = signal<SubjectWeight[]>([]);
  private readonly overrides = signal<Record<string, number>>({});
  protected readonly failure = signal<string | null>(null);
  protected readonly saving = signal(false);
  private readonly weekly = signal(50);

  protected readonly rows = computed(() => {
    const ov = this.overrides();
    const base = this.base();
    const raw = base.map((s) => s.suggested * (ov[s.subject] ?? 1));
    const total = raw.reduce((a, b) => a + b, 0) || 1;
    return base.map((s, i) => {
      const share = (100 * raw[i]) / total;
      return { ...s, share, delta: Math.round(share) - Math.round(s.suggested) };
    });
  });
  protected readonly scale = computed(
    () => Math.max(25, ...this.rows().map((r) => Math.max(r.share, r.suggested))) * 1.1,
  );
  protected readonly week = computed(() => {
    const n = this.weekly();
    const top = [...this.rows()]
      .sort((a, b) => b.share - a.share)
      .slice(0, 3)
      .map((r) => `${r.name} ${Math.round((r.share / 100) * n)}`);
    return `${n} questões · ${top.join(' · ')} · …`;
  });

  constructor() {
    this.api.plan().then(
      (p: Plan) => {
        this.base.set(p.subjects);
        this.weekly.set(p.weekly_questions);
        const ov: Record<string, number> = {};
        for (const s of p.subjects) if (s.override !== 1) ov[s.subject] = s.override;
        this.overrides.set(ov);
      },
      (error) => {
        if (error instanceof ApiError && error.detail === 'goal_missing') {
          void this.router.navigateByUrl('/provas/comecar');
          return;
        }
        this.failure.set('Não deu para carregar os pesos agora.');
      },
    );
  }

  protected bump(subject: string, dir: 1 | -1): void {
    this.overrides.update((ov) => {
      const now = ov[subject] ?? 1;
      const next = Math.max(0, Math.min(4, Math.round((now + dir * STEP) * 100) / 100));
      return { ...ov, [subject]: next };
    });
  }

  protected reset(): void {
    this.overrides.set({});
  }

  protected async save(): Promise<void> {
    this.saving.set(true);
    this.failure.set(null);
    try {
      await this.api.setWeights(this.overrides());
      void this.router.navigateByUrl('/provas/ajustes');
    } catch {
      this.failure.set('Não deu para salvar agora. Tente de novo.');
    } finally {
      this.saving.set(false);
    }
  }
}

/** Ajustes do módulo: objetivo, rotina, prova, plano e recomeçar. */
@Component({
  selector: 'app-provas-settings',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DecimalPipe],
  styleUrl: './provas.css',
  template: `
    <div class="stack">
      <a class="back" routerLink="/provas">‹ Provas</a>
      <h1 class="t">Ajustes do módulo</h1>
      @if (g(); as g) {
        <section class="sec">
          <p class="eyebrow">Objetivo</p>
          <div class="tile rows">
            <a
              class="row"
              routerLink="/provas/comecar"
              [queryParams]="{ passo: 1, voltar: 'ajustes' }"
            >
              <span
                ><small class="top">1ª opção</small
                ><b>{{
                  g.course ? g.course.name + ' · ' + g.course.institution_short : 'Escolher curso'
                }}</b></span
              >
              <span class="chev" aria-hidden="true">›</span>
            </a>
            <a
              class="row"
              routerLink="/provas/comecar"
              [queryParams]="{ passo: 1, voltar: 'ajustes' }"
            >
              <span
                ><small class="top">2ª opção</small
                ><b>{{
                  g.second_course
                    ? g.second_course.name + ' · ' + g.second_course.institution_short
                    : 'Nenhuma'
                }}</b></span
              >
              <span class="chev" aria-hidden="true">›</span>
            </a>
            <a
              class="row"
              routerLink="/provas/comecar"
              [queryParams]="{ passo: 1, voltar: 'ajustes' }"
            >
              <span
                ><small class="top">Concorrendo por</small
                ><b>{{ g.modality === 'cotas' ? 'Cotas' : 'Ampla concorrência' }}</b></span
              >
              <span class="chev" aria-hidden="true">›</span>
            </a>
            <div class="row">
              <span
                ><small class="top">Data da prova</small><b>{{ examDate() }}</b></span
              >
              @if (g.exam_date_estimated) {
                <span class="muted tiny">atualiza com o edital</span>
              }
            </div>
          </div>
        </section>

        <section class="sec">
          <p class="eyebrow">Rotina</p>
          <div class="tile rows">
            <a
              class="row"
              routerLink="/provas/comecar"
              [queryParams]="{ passo: 2, voltar: 'ajustes' }"
            >
              <span
                ><small class="top">Tempo</small
                ><b>{{ g.hours_per_week }} h por semana · {{ daysText(g.days) }}</b></span
              >
              <span class="chev" aria-hidden="true">›</span>
            </a>
            <div class="row">
              <span><b>Lembrete diário</b><small>Se a sessão do dia não foi feita</small></span>
              <button
                type="button"
                class="sw"
                role="switch"
                aria-label="Lembrete diário"
                [attr.aria-checked]="g.reminder"
                (click)="toggle('reminder')"
              >
                <i></i>
              </button>
            </div>
          </div>
        </section>

        <section class="sec">
          <p class="eyebrow">Prova</p>
          <div class="tile rows">
            <a
              class="row"
              routerLink="/provas/comecar"
              [queryParams]="{ passo: 2, voltar: 'ajustes' }"
            >
              <span
                ><small class="top">Língua estrangeira</small
                ><b>{{ g.language === 'ingles' ? 'Inglês' : 'Espanhol' }}</b></span
              >
              <span class="chev" aria-hidden="true">›</span>
            </a>
            @if (g.exam !== 'psum') {
              <div class="row">
                <span>
                  <small class="top">Redação · sua estimativa</small>
                  <b>{{
                    g.essay_estimate !== null
                      ? (g.essay_estimate | number: '1.0-0')
                      : 'Não informada'
                  }}</b>
                  <small>Não corrigimos redação; o número entra na sua média.</small>
                </span>
                <span class="essay">
                  <input
                    class="field"
                    type="text"
                    inputmode="numeric"
                    aria-label="Nota estimada da redação"
                    placeholder="Ex.: 760"
                    [value]="essayText()"
                    (input)="essayText.set($any($event.target).value)"
                  />
                  <button type="button" class="tlink small" (click)="saveEssay()">Salvar</button>
                </span>
              </div>
            }
          </div>
        </section>

        <section class="sec">
          <p class="eyebrow">Plano</p>
          <div class="tile rows">
            <a class="row" routerLink="/provas/pesos">
              <span
                ><b>Pesos das matérias</b
                ><small>{{
                  g.adjusted_weights
                    ? g.adjusted_weights +
                      (g.adjusted_weights === 1 ? ' ajustado por você' : ' ajustados por você')
                    : 'Como sugerido'
                }}</small></span
              >
              <span class="chev" aria-hidden="true">›</span>
            </a>
            <button type="button" class="row" (click)="diagnostic()" [disabled]="busy()">
              <span
                ><b>Refazer o diagnóstico</b
                ><small
                  >12 questões
                  @if (g.last_diagnostic_at) {
                    · último em {{ lastDiag() }}
                  }
                </small></span
              >
              <span class="chev" aria-hidden="true">›</span>
            </button>
            <div class="row">
              <span
                ><b>Erros viram cards</b
                ><small>Em "Erros · {{ g.exam_name }}", na revisão de Hoje</small></span
              >
              <button
                type="button"
                class="sw"
                role="switch"
                aria-label="Erros viram cards"
                [attr.aria-checked]="g.errors_to_cards"
                (click)="toggle('errors_to_cards')"
              >
                <i></i>
              </button>
            </div>
          </div>
        </section>

        @if (failure()) {
          <p class="error" role="alert">{{ failure() }}</p>
        }

        @if (confirming()) {
          <section class="tile pad sec">
            <p class="sub">
              Recomeçar apaga o plano e começa do passo 1. Suas respostas antigas ficam guardadas,
              mas não contam no plano novo.
            </p>
            <div class="pills">
              <button
                type="button"
                class="btn inline danger-tone"
                (click)="restart()"
                [disabled]="busy()"
              >
                Recomeçar
              </button>
              <button type="button" class="tlink" (click)="confirming.set(false)">Cancelar</button>
            </div>
          </section>
        } @else {
          <button type="button" class="tlink danger start" (click)="confirming.set(true)">
            Recomeçar o plano do zero
          </button>
        }
      } @else if (failure()) {
        <p class="error" role="alert">{{ failure() }}</p>
      } @else {
        <p class="loading">Carregando…</p>
      }
    </div>
  `,
  styles: `
    .top {
      margin: 0 0 2px !important;
    }
    .tiny {
      font-size: 12px;
    }
    .small {
      font-size: 13.5px;
    }
    .essay {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .essay .field {
      width: 92px;
      min-height: 40px;
    }
    .start {
      align-self: flex-start;
    }
    .danger-tone {
      background: var(--mn-again-bg);
      color: var(--mn-again);
    }
    .danger-tone:hover {
      background: var(--mn-again-bg);
      color: var(--mn-again);
    }
  `,
})
export class ProvasSettings {
  private readonly api = inject(ProvasApi);
  private readonly router = inject(Router);

  protected readonly g = signal<Goal | null>(null);
  protected readonly failure = signal<string | null>(null);
  protected readonly busy = signal(false);
  protected readonly confirming = signal(false);
  protected readonly essayText = signal('');
  protected readonly daysText = daysText;

  protected readonly examDate = computed(() => {
    const d = this.g()?.exam_date;
    if (!d) return 'A definir';
    const date = new Date(`${d}T12:00:00`);
    const label = date.toLocaleDateString('pt-BR', { month: 'long', year: 'numeric' });
    return this.g()?.exam_date_estimated ? `${label} · prevista` : date.toLocaleDateString('pt-BR');
  });
  protected readonly lastDiag = computed(() => {
    const at = this.g()?.last_diagnostic_at;
    return at ? new Date(at).toLocaleDateString('pt-BR', { day: 'numeric', month: 'long' }) : '';
  });

  constructor() {
    this.api.goal().then(
      (g) => {
        this.g.set(g);
        this.essayText.set(g.essay_estimate !== null ? String(g.essay_estimate) : '');
      },
      (error) => {
        if (error instanceof ApiError && error.detail === 'goal_missing') {
          void this.router.navigateByUrl('/provas/comecar');
          return;
        }
        this.failure.set('Não deu para carregar os ajustes.');
      },
    );
  }

  protected async toggle(field: 'reminder' | 'errors_to_cards'): Promise<void> {
    const g = this.g();
    if (!g) return;
    const value = !g[field];
    this.g.set({ ...g, [field]: value });
    try {
      this.g.set(await this.api.patchGoal({ [field]: value }));
    } catch {
      this.g.set(g);
      this.failure.set('Não deu para salvar agora.');
    }
  }

  protected async saveEssay(): Promise<void> {
    const raw = this.essayText().trim().replace(',', '.');
    const value = raw ? Number(raw) : null;
    if (value !== null && (!Number.isFinite(value) || value < 0 || value > 1000)) {
      this.failure.set('A nota da redação vai de 0 a 1000.');
      return;
    }
    this.failure.set(null);
    try {
      this.g.set(await this.api.patchGoal({ essay_estimate: value }));
    } catch {
      this.failure.set('Não deu para salvar agora.');
    }
  }

  protected async diagnostic(): Promise<void> {
    this.busy.set(true);
    try {
      const s = await this.api.startSession('diagnostic');
      void this.router.navigate(['/provas/sessao', s.id]);
    } catch {
      this.failure.set('Não deu para montar o diagnóstico agora.');
      this.busy.set(false);
    }
  }

  protected async restart(): Promise<void> {
    this.busy.set(true);
    try {
      await this.api.restart();
      void this.router.navigateByUrl('/provas/comecar');
    } catch {
      this.failure.set('Não deu para recomeçar agora.');
      this.busy.set(false);
    }
  }
}
