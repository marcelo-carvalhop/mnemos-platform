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

      <header class="top">
        <p class="kicker">{{ kicker() }}</p>
        <h2 id="paywall-title">{{ title() }}</h2>
        <p class="lede">{{ lede() }}</p>
      </header>

      @if (reason() !== 'decks') {
        <ul class="gains" aria-label="O que a IA faz por você">
          <li>
            <span class="ico" aria-hidden="true">✦</span>
            <span
              ><strong>Cards prontos em segundos</strong> de um assunto, texto, foto ou PDF.</span
            >
          </li>
          <li>
            <span class="ico" aria-hidden="true">✓</span>
            <span><strong>Você aprova cada um</strong> antes de ele ir para o baralho.</span>
          </li>
          <li>
            <span class="ico" aria-hidden="true">↺</span>
            <span><strong>Geração que falha não gasta</strong> crédito.</span>
          </li>
        </ul>
      }

      <app-plan-picker [reason]="reason()" [mode]="reason() === 'credits' ? 'packs' : 'plans'" />

      <button type="button" class="later" (click)="close()">{{ laterLabel() }}</button>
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

  protected readonly kicker = computed(() =>
    this.reason() === 'decks'
      ? 'Plano grátis: até 3 baralhos'
      : this.reason() === 'credits'
        ? 'Abastecer a carteira'
        : 'Gerar com IA',
  );
  protected readonly title = computed(() => {
    const subject = this.subject().replace(/\s+/g, ' ').trim();
    if (this.reason() === 'decks') return 'Seu próximo baralho está a um passo';
    if (subject && this.cards()) {
      const short = subject.length > 40 ? `${subject.slice(0, 38).trimEnd()}…` : subject;
      return `${this.cards()} cards sobre "${short}", prontos em segundos`;
    }
    return 'Deixe a IA escrever seus cards';
  });
  protected readonly lede = computed(() => {
    if (this.reason() === 'decks')
      return 'Com o Essencial seus baralhos não têm limite, e você ainda ganha 50 créditos de IA por mês.';
    if (this.reason() === 'credits')
      return 'Ler um PDF ou foto precisa de créditos. Abasteça a carteira e continue de onde parou.';
    return 'Escolha um plano e gere agora. O que você escreveu aqui continua aqui.';
  });
  protected readonly laterLabel = computed(() =>
    this.reason() === 'decks' ? 'Agora não' : 'Agora não, vou escrever eu mesmo',
  );

  constructor() {
    effect(() => this.sheet()?.nativeElement.focus());
  }

  protected close(): void {
    this.closed.emit();
  }
}
