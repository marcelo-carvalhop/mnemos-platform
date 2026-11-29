import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  input,
  output,
  viewChild,
} from '@angular/core';
import { PlanPicker } from './plan-picker';

export type PaywallReason = 'ai' | 'credits' | 'decks';

/**
 * O paywall: aparece na hora em que a pessoa quis algo que o plano dela não
 * tem, fala do que ela pediu ("8 cards sobre Ciclo de Krebs") e deixa escolher
 * e pagar ali mesmo. Fechar não perde nada do que ela escreveu.
 */
@Component({
  selector: 'app-paywall',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [PlanPicker],
  styleUrl: './paywall.css',
  host: { '(document:keydown.escape)': 'close()' },
  template: `
    <div class="scrim" (click)="close()"></div>
    <section
      class="sheet"
      role="dialog"
      aria-modal="true"
      aria-labelledby="paywall-title"
      #sheet
      tabindex="-1"
    >
      <button type="button" class="x" aria-label="Fechar" (click)="close()">
        <svg
          aria-hidden="true"
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        >
          <path d="M6 6l12 12M18 6L6 18" />
        </svg>
      </button>

      <h2 id="paywall-title" class="sr">{{ title() }}</h2>

      <app-plan-picker
        [reason]="reason()"
        [mode]="reason() === 'credits' ? 'packs' : 'plans'"
        (paid)="close()"
      />
    </section>
  `,
})
export class Paywall {
  private readonly sheet = viewChild<ElementRef<HTMLElement>>('sheet');

  readonly reason = input<PaywallReason>('ai');
  /** O que a pessoa pediu, para o paywall falar disso. */
  readonly subject = input<string>('');
  readonly cards = input<number>(0);
  readonly closed = output<void>();

  protected readonly title = computed(() => {
    const subject = this.subject().replace(/\s+/g, ' ').trim();
    if (this.reason() === 'decks') return 'Seu próximo baralho está a um passo';
    if (subject && this.cards()) {
      const short = subject.length > 40 ? `${subject.slice(0, 38).trimEnd()}…` : subject;
      return `${this.cards()} cards sobre "${short}", prontos em segundos`;
    }
    return 'Deixe a IA escrever seus cards';
  });

  constructor() {
    effect(() => this.sheet()?.nativeElement.focus());
  }

  protected close(): void {
    this.closed.emit();
  }
}
