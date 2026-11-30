import { ChangeDetectionStrategy, Component, computed, inject, output } from '@angular/core';
import {
  ACCENTS,
  AppearanceService,
  type CardFont,
  type CardSize,
  type Mode,
} from '../core/appearance';

/**
 * Personalizar: a cor, claro/escuro/sistema e o texto do card. Cada toque
 * vale na hora, na tela inteira; fica salvo na conta.
 */
@Component({
  selector: 'app-personalize',
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './personalize.css',
  template: `
    <div class="head">
      <h2>Personalizar</h2>
      <button type="button" class="x" aria-label="Fechar" (click)="closed.emit()">
        <svg
          aria-hidden="true"
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        >
          <path d="M6 6l12 12M18 6L6 18" />
        </svg>
      </button>
    </div>

    <div class="group">
      <p class="label">Cor</p>
      <div class="swatches" role="radiogroup" aria-label="Cor">
        @for (a of accents; track a.id) {
          <button
            type="button"
            class="sw"
            role="radio"
            [attr.aria-checked]="a.id === value().accent"
            [attr.aria-label]="a.name"
            [class.on]="a.id === value().accent"
            [style.--sw]="dark() ? a.dark : a.light"
            (click)="appearance.set({ accent: a.id })"
          ></button>
        }
      </div>
      <p class="picked">{{ accentName() }}</p>
    </div>

    <div class="group">
      <p class="label">Aparência</p>
      <div class="segs" role="radiogroup" aria-label="Aparência">
        @for (m of modes; track m.id) {
          <button
            type="button"
            class="seg"
            role="radio"
            [class.on]="value().mode === m.id"
            [attr.aria-checked]="value().mode === m.id"
            (click)="appearance.set({ mode: m.id })"
          >
            {{ m.label }}
          </button>
        }
      </div>
    </div>

    <div class="group">
      <p class="label">Tamanho do texto dos cards</p>
      <div class="segs" role="radiogroup" aria-label="Tamanho do texto dos cards">
        @for (z of sizes; track z.id) {
          <button
            type="button"
            class="seg"
            role="radio"
            [class.on]="value().size === z.id"
            [attr.aria-checked]="value().size === z.id"
            [attr.aria-label]="z.label"
            (click)="appearance.set({ size: z.id })"
          >
            <span class="aa" [style.font-size.px]="z.px">Aa</span>
          </button>
        }
      </div>
    </div>

    <div class="group">
      <p class="label">Fonte dos cards</p>
      <div class="segs two" role="radiogroup" aria-label="Fonte dos cards">
        @for (f of fonts; track f.id) {
          <button
            type="button"
            class="seg"
            role="radio"
            [class.on]="value().font === f.id"
            [attr.aria-checked]="value().font === f.id"
            (click)="appearance.set({ font: f.id })"
          >
            <span [class.serif]="f.id === 'serif'">{{ f.label }}</span>
          </button>
        }
      </div>
    </div>

    <p class="fine">Fica salvo na sua conta e vale em todos os seus aparelhos.</p>
  `,
})
export class Personalize {
  protected readonly appearance = inject(AppearanceService);
  readonly closed = output<void>();

  protected readonly accents = ACCENTS;
  protected readonly value = this.appearance.value;
  protected readonly dark = computed(() => {
    this.appearance.systemDark();
    this.value();
    return this.appearance.isDark();
  });
  protected readonly accentName = computed(
    () => ACCENTS.find((a) => a.id === this.value().accent)?.name ?? '',
  );

  protected readonly modes: { id: Mode; label: string }[] = [
    { id: 'claro', label: 'Claro' },
    { id: 'escuro', label: 'Escuro' },
    { id: 'sistema', label: 'Sistema' },
  ];
  protected readonly sizes: { id: CardSize; label: string; px: number }[] = [
    { id: 'p', label: 'Pequeno', px: 13 },
    { id: 'm', label: 'Médio', px: 16 },
    { id: 'g', label: 'Grande', px: 20 },
  ];
  protected readonly fonts: { id: CardFont; label: string }[] = [
    { id: 'serif', label: 'Serifada' },
    { id: 'sans', label: 'Sem serifa' },
  ];
}
