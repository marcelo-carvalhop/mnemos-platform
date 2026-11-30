import { Injectable, effect, inject, signal, untracked } from '@angular/core';
import { Store } from './store';

export type Accent = 'marinho' | 'rosa' | 'verde' | 'roxo' | 'petroleo' | 'grafite' | 'terracota';
export type Mode = 'claro' | 'escuro' | 'sistema';
export type CardSize = 'p' | 'm' | 'g';
export type CardFont = 'serif' | 'sans';

export interface Appearance {
  accent: Accent;
  mode: Mode;
  size: CardSize;
  font: CardFont;
}

/** As cores do Personalizar, com a amostra de cada uma no claro e no escuro. */
export const ACCENTS: { id: Accent; name: string; light: string; dark: string }[] = [
  { id: 'marinho', name: 'Marinho', light: '#0f1c3d', dark: '#8fb0ee' },
  { id: 'rosa', name: 'Rosa', light: '#b8326e', dark: '#ee7aa8' },
  { id: 'verde', name: 'Verde', light: '#1f6b4c', dark: '#5fc795' },
  { id: 'roxo', name: 'Roxo', light: '#5b3aa6', dark: '#a993f5' },
  { id: 'petroleo', name: 'Petróleo', light: '#14606f', dark: '#4fc0d0' },
  { id: 'grafite', name: 'Grafite', light: '#2b2d33', dark: '#d4d7dd' },
  { id: 'terracota', name: 'Terracota', light: '#c1541b', dark: '#f0915f' },
];

const DEFAULTS: Appearance = { accent: 'marinho', mode: 'sistema', size: 'm', font: 'serif' };
/** O mesmo nome que o script do index.html lê antes da primeira pintura. */
const LOCAL_KEY = 'mnemos.appearance';
/** Configuração sincronizada: vale em todo aparelho da conta. */
const SETTING_KEY = 'appearance';

/**
 * A aparência escolhida no Personalizar: cor, claro/escuro/sistema e o texto
 * do card. Mora em `user_settings` (segue a conta para outros aparelhos) e,
 * de cópia, no navegador, para a tela abrir já com o tema certo.
 */
@Injectable({ providedIn: 'root' })
export class AppearanceService {
  private readonly store = inject(Store);
  private readonly media =
    typeof matchMedia === 'function' ? matchMedia('(prefers-color-scheme: dark)') : null;

  readonly value = signal<Appearance>(readLocal());
  /** O sistema está no escuro agora (vale para "Sistema"). */
  readonly systemDark = signal(this.media?.matches ?? false);

  constructor() {
    this.media?.addEventListener('change', (e) => this.systemDark.set(e.matches));
    effect(() => apply(this.value(), this.systemDark()));
    // Mudou em outro aparelho (chegou pela sincronização): segue.
    effect(() => {
      const row = this.store.settings().find((s) => s.key === SETTING_KEY);
      const synced = row ? parse(row.value) : null;
      if (!synced) return;
      untracked(() => {
        if (JSON.stringify(synced) === JSON.stringify(this.value())) return;
        this.value.set(synced);
        writeLocal(synced);
      });
    });
  }

  /** Está no escuro de fato (escolhido ou pelo sistema). */
  isDark(): boolean {
    const mode = this.value().mode;
    return mode === 'escuro' || (mode === 'sistema' && this.systemDark());
  }

  set(patch: Partial<Appearance>): void {
    const next = { ...this.value(), ...patch };
    this.value.set(next);
    writeLocal(next);
    this.store.setSetting(SETTING_KEY, JSON.stringify(next));
  }
}

function parse(raw: string | null): Appearance | null {
  if (!raw) return null;
  try {
    const v = JSON.parse(raw) as Partial<Appearance>;
    return {
      accent: ACCENTS.some((a) => a.id === v.accent) ? (v.accent as Accent) : DEFAULTS.accent,
      mode: v.mode === 'claro' || v.mode === 'escuro' ? v.mode : 'sistema',
      size: v.size === 'p' || v.size === 'g' ? v.size : 'm',
      font: v.font === 'sans' ? 'sans' : 'serif',
    };
  } catch {
    return null;
  }
}

function readLocal(): Appearance {
  try {
    return parse(localStorage.getItem(LOCAL_KEY)) ?? DEFAULTS;
  } catch {
    return DEFAULTS;
  }
}

function writeLocal(a: Appearance): void {
  try {
    localStorage.setItem(LOCAL_KEY, JSON.stringify(a));
  } catch {
    /* sem armazenamento: vale até fechar a aba */
  }
}

function apply(a: Appearance, systemDark: boolean): void {
  if (typeof document === 'undefined') return;
  const dark = a.mode === 'escuro' || (a.mode === 'sistema' && systemDark);
  const root = document.documentElement;
  root.dataset['tone'] = dark ? 'dark' : 'light';
  root.dataset['accent'] = a.accent;
  root.dataset['cardSize'] = a.size;
  root.dataset['cardFont'] = a.font;
  // A barra do navegador no celular acompanha o fundo.
  const surface = getComputedStyle(root).getPropertyValue('--mn-surface').trim();
  document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
    if (surface) m.setAttribute('content', surface);
  });
}
