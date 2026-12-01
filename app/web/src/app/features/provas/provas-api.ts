import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom, type Observable } from 'rxjs';
import { toFailure } from '../../core/api';
import { API_BASE_URL } from '../../core/config';

/** As formas do servidor (`backend/app/provas/router.py`). */

export type Area = 'linguagens' | 'humanas' | 'natureza' | 'matematica';

export interface Course {
  id: string;
  name: string;
  institution: string;
  institution_short: string;
  campus: string;
  city: string;
  state: string;
  degree: string;
  shift: string;
  weights: Record<string, number>;
  cutoffs: Record<string, number>;
  sisu_year: number;
  /** "sisu" ou "vestibular" (prova própria, como o PSUM da Unit). */
  admission: 'sisu' | 'vestibular' | string;
  admission_note: string | null;
}

export type Level = 'fraco' | 'ok' | 'forte';
export type StartMode = 'diagnostic' | 'self' | 'basic';

export interface GoalIn {
  course_id: string | null;
  second_course_id: string | null;
  modality: 'ampla' | 'cotas';
  exam_date?: string | null;
  hours_per_week: number;
  days: number[];
  language: 'ingles' | 'espanhol';
  prior_score: number | null;
  start_mode: StartMode;
  self_levels: Partial<Record<Area, Level>>;
  essay_estimate?: number | null;
  errors_to_cards?: boolean;
  reminder?: boolean;
}

export interface Goal {
  id: string;
  exam: string;
  exam_name: string;
  course: Course | null;
  second_course: Course | null;
  modality: 'ampla' | 'cotas';
  exam_date: string | null;
  exam_date_estimated: boolean;
  hours_per_week: number;
  days: number[];
  language: 'ingles' | 'espanhol';
  prior_score: number | null;
  start_mode: StartMode;
  self_levels: Partial<Record<Area, Level>>;
  essay_estimate: number | null;
  errors_to_cards: boolean;
  reminder: boolean;
  adjusted_weights: number;
  created_at: string;
  diagnostic_done: boolean;
  last_diagnostic_at: string | null;
}

export interface SubjectWeight {
  subject: string;
  name: string;
  area: Area;
  suggested: number;
  share: number;
  override: number;
}

export interface FocusTopic {
  topic: string;
  name: string;
  subject: string;
  presence: number;
  why: string;
}

export interface Plan {
  days_left: number;
  exam_date: string;
  exam_date_estimated: boolean;
  weekly_questions: number;
  per_day: number;
  minutes_per_day: number;
  study_days: number[];
  simulados_per_month: number;
  subjects: SubjectWeight[];
  focus: FocusTopic[];
  cutoff: number | null;
}

export interface Suggestion {
  topic: string;
  name: string;
  subject: string;
  subject_name: string;
  area: Area;
  presence: number;
  accuracy: number | null;
  answered: number;
  available: number;
  count: number;
  why: string;
  editions: number;
}

export interface TopicChoice {
  topic: string;
  name: string;
  presence: number;
  total: number;
  available: number;
  answered: number;
  accuracy: number | null;
}

export interface TopicCatalog {
  ready: boolean;
  editions: number;
  exam_name: string;
  areas: {
    area: Area;
    name: string;
    subjects: { subject: string; name: string; topics: TopicChoice[] }[];
  }[];
}

export interface SessionOptions {
  topic?: string;
  topics?: string[];
  count?: number;
  include_wrong?: boolean;
  order?: 'recent' | 'mixed';
}

export interface Home {
  goal: Goal;
  days_left: number;
  week_index: number;
  today: {
    session_id: string | null;
    kind: 'daily' | 'diagnostic' | string;
    total: number;
    done: number;
    finished: boolean;
    minutes: number;
    mix: { label: string; count: number }[];
    why: string;
    topic: string | null;
    topic_name: string | null;
    subject_name: string | null;
  };
  suggestion: Suggestion | null;
  estimate: {
    weighted: number | null;
    areas: Record<string, number>;
    answered: number;
    cutoff: number | null;
    change_30d: number | null;
    method: 'accuracy' | 'points' | string;
    max: number | null;
    hits: number | null;
    hits_max: number | null;
  };
  week: { label: string; state: 'done' | 'partial' | 'todo' | 'off' }[];
  error_cards: number;
  questions_available: number;
}

export interface Alternative {
  letter: string;
  text: string | null;
  image: string | null;
}

export interface AttemptResult {
  attempt_id: string;
  choice: string | null;
  correct: boolean;
  answer: string;
  explanation: string | null;
  trap: string | null;
  card_id: string | null;
}

export interface Question {
  id: string;
  year: number;
  number: number;
  kind: 'multiple_choice' | 'true_false' | string;
  origin: 'official' | 'similar' | string;
  area: Area;
  area_name: string;
  subject: string | null;
  subject_name: string | null;
  topic: string | null;
  topic_name: string | null;
  topic_presence: number | null;
  editions: number;
  source_label: string;
  context: string | null;
  stem: string | null;
  alternatives: Alternative[];
  reason: 'plan' | 'retry' | 'diagnostic' | 'topic' | string;
  result: AttemptResult | null;
}

export interface StudySession {
  id: string;
  kind: 'daily' | 'diagnostic' | 'topic' | 'retry' | string;
  topic: string | null;
  topic_name: string | null;
  total: number;
  done: number;
  correct: number;
  finished: boolean;
  why: string;
  questions: Question[];
  exam_name: string;
}

export interface SessionResult {
  session_id: string;
  kind: string;
  correct: number;
  total: number;
  minutes: number;
  areas: { area: string; name: string; correct: number; total: number }[];
  retried: { area: string; name: string; correct: number; total: number } | null;
  errors: {
    attempt_id: string;
    question_id: string;
    idea: string;
    source: string;
    card_id: string | null;
  }[];
  estimate_before: number | null;
  estimate_after: number | null;
  highlight: string | null;
  topics: {
    topic: string;
    name: string;
    correct: number;
    total: number;
    before: number | null;
    after: number;
  }[];
  next: Suggestion | null;
}

export interface ExamProfile {
  exam: string;
  exam_name: string;
  window: number;
  first_year: number | null;
  last_year: number | null;
  editions: number;
  questions: number;
  classified: number;
  pareto_topics: number;
  pareto_share: number;
  topics_total: number;
  pareto_mastered: number;
  subjects: { key: string; name: string; share: number }[];
  areas: { key: string; name: string; share: number }[];
  returns: {
    topic: string;
    name: string;
    subject: string;
    presence: number;
    share: number;
    accuracy: number | null;
    answered: number;
  }[];
  formats: { key: string; name: string; share: number }[];
  rising: { key: string; name: string; change: number }[];
  falling: { key: string; name: string; change: number }[];
}

export interface Readiness {
  course: Course | null;
  modality: string;
  weighted: number | null;
  cutoff: number | null;
  areas: { area: Area; name: string; score: number | null; answered: number; max: number | null }[];
  essay_estimate: number | null;
  series: { day: string; value: number }[];
  seconds_per_question: number | null;
  losses: { topic: string; name: string; presence: number; accuracy: number; answered: number }[];
  answered: number;
  method: string;
  max: number | null;
  hits: number | null;
  hits_max: number | null;
}

/** Ordem das áreas em toda tela: a do caderno do Enem. */
export const AREA_ORDER: Area[] = ['linguagens', 'humanas', 'natureza', 'matematica'];
export const AREA_NAMES: Record<Area, string> = {
  linguagens: 'Linguagens',
  humanas: 'Ciências Humanas',
  natureza: 'Ciências da Natureza',
  matematica: 'Matemática',
};

@Injectable({ providedIn: 'root' })
export class ProvasApi {
  private readonly http = inject(HttpClient);
  private readonly base = `${inject(API_BASE_URL)}/v1/exams`;

  private async call<T>(request: Observable<T>): Promise<T> {
    try {
      return await firstValueFrom(request);
    } catch (error) {
      throw toFailure(error);
    }
  }

  courses(q: string): Promise<{ courses: Course[] }> {
    return this.call(
      this.http.get<{ courses: Course[] }>(`${this.base}/courses`, { params: { q } }),
    );
  }
  goal(): Promise<Goal> {
    return this.call(this.http.get<Goal>(`${this.base}/goal`));
  }
  saveGoal(body: GoalIn): Promise<Goal> {
    return this.call(this.http.put<Goal>(`${this.base}/goal`, body));
  }
  patchGoal(body: Partial<GoalIn>): Promise<Goal> {
    return this.call(this.http.patch<Goal>(`${this.base}/goal`, body));
  }
  restart(): Promise<{ restarted: boolean }> {
    return this.call(this.http.post<{ restarted: boolean }>(`${this.base}/goal/restart`, {}));
  }
  plan(): Promise<Plan> {
    return this.call(this.http.get<Plan>(`${this.base}/plan`));
  }
  setWeights(overrides: Record<string, number>): Promise<{ subjects: SubjectWeight[] }> {
    return this.call(
      this.http.put<{ subjects: SubjectWeight[] }>(`${this.base}/weights`, { overrides }),
    );
  }
  home(): Promise<Home> {
    return this.call(this.http.get<Home>(`${this.base}/home`));
  }
  startSession(kind: string, options: SessionOptions = {}): Promise<StudySession> {
    return this.call(this.http.post<StudySession>(`${this.base}/sessions`, { kind, ...options }));
  }
  topics(): Promise<TopicCatalog> {
    return this.call(this.http.get<TopicCatalog>(`${this.base}/topics`));
  }
  session(id: string): Promise<StudySession> {
    return this.call(this.http.get<StudySession>(`${this.base}/sessions/${id}`));
  }
  answer(
    sessionId: string,
    questionId: string,
    choice: string | null,
    elapsedMs: number,
  ): Promise<AttemptResult> {
    return this.call(
      this.http.post<AttemptResult>(`${this.base}/sessions/${sessionId}/answers`, {
        question_id: questionId,
        choice,
        elapsed_ms: elapsedMs,
      }),
    );
  }
  finish(sessionId: string): Promise<SessionResult> {
    return this.call(
      this.http.post<SessionResult>(`${this.base}/sessions/${sessionId}/finish`, {}),
    );
  }
  removeCard(attemptId: string): Promise<{ card_id: string | null }> {
    return this.call(
      this.http.delete<{ card_id: string | null }>(`${this.base}/attempts/${attemptId}/card`),
    );
  }
  restoreCard(attemptId: string): Promise<{ card_id: string | null }> {
    return this.call(
      this.http.post<{ card_id: string | null }>(`${this.base}/attempts/${attemptId}/card`, {}),
    );
  }
  profile(): Promise<ExamProfile> {
    return this.call(this.http.get<ExamProfile>(`${this.base}/profile`));
  }
  readiness(): Promise<Readiness> {
    return this.call(this.http.get<Readiness>(`${this.base}/readiness`));
  }
}

/** Texto do enem.dev (markdown simples) em blocos: parágrafos e imagens. */
export type Block = { kind: 'p'; text: string } | { kind: 'img'; src: string };

export function blocks(markdown: string | null | undefined): Block[] {
  if (!markdown) return [];
  const out: Block[] = [];
  const image = /!\[[^\]]*\]\(([^)\s]+)\)/g;
  for (const chunk of markdown.split(/\n\s*\n/)) {
    let last = 0;
    for (const match of chunk.matchAll(image)) {
      const before = clean(chunk.slice(last, match.index));
      if (before) out.push({ kind: 'p', text: before });
      out.push({ kind: 'img', src: match[1] });
      last = (match.index ?? 0) + match[0].length;
    }
    const rest = clean(chunk.slice(last));
    if (rest) out.push({ kind: 'p', text: rest });
  }
  return out;
}

/**
 * Tira a marcação do markdown e deixa o texto: a ênfase (`*x*`, `_x_`) some,
 * os escapes (`\[...\]`) voltam a ser o caractere, e os títulos perdem o `#`.
 */
export function clean(text: string): string {
  return text
    .replace(/\*\*|__/g, '')
    .replace(/(^|[\s("“'])[*_](?=\S)/gm, '$1')
    .replace(/(\S)[*_](?=[\s,.;:!?)"”']|$)/gm, '$1')
    .replace(/\\([\\`*_{}[\]()#+\-.!>|~])/g, '$1')
    .replace(/^#+\s*/gm, '')
    .replace(/[ \t]+\n/g, '\n')
    .trim();
}

export function plural(n: number, one: string, many: string): string {
  return `${n.toLocaleString('pt-BR')} ${n === 1 ? one : many}`;
}

export const DAY_NAMES = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo'];
export const DAY_LETTERS = ['S', 'T', 'Q', 'Q', 'S', 'S', 'D'];

export function daysText(days: number[]): string {
  const sorted = [...days].sort();
  if (sorted.join() === '0,1,2,3,4') return 'seg a sex';
  if (sorted.length === 7) return 'todos os dias';
  const short = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom'];
  return sorted.map((d) => short[d]).join(', ');
}
