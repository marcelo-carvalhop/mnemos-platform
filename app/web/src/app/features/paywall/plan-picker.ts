import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { ApiError, Offline } from '../../core/api';
import { Credits, brl, type Product } from '../../core/credits';

export type PickerReason = 'ai' | 'credits' | 'decks' | 'wallet';
/** Planos (para quem quer assinar ou subir) ou pacotes (para quem já assina). */
export type PickerMode = 'plans' | 'packs';

/** Onde a pessoa estava, para voltar depois de pagar. */
const RETURN_KEY = 'mnemos.after-payment';

interface Option {
  id: string;
  name: string;
  desc: string;
  price: string;
  per: string;
  badge: string;
  plan: boolean;
  subscription: Product;
  oneMonth: Product;
}

/**
 * Escolher e pagar num lugar só: os planos acima do atual e os pacotes de
 * créditos como opções, a forma de pagar (cartão ou Pix) e um botão que leva
 * direto ao Asaas. Usado no paywall e na Carteira.
 */
@Component({
  selector: 'app-plan-picker',
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './plan-picker.css',
  template: `
    @if (wallet(); as w) {
      <div class="options" role="radiogroup" aria-label="Escolha o plano">
        @for (o of options(); track o.id) {
          <button
            type="button"
            role="radio"
            class="option"
            [class.on]="selected() === o.id"
            [attr.aria-checked]="selected() === o.id"
            (click)="selected.set(o.id)"
          >
            @if (o.badge) {
              <span class="badge" [class.ai]="o.id === 'ia'">{{ o.badge }}</span>
            }
            <span class="dot" aria-hidden="true"></span>
            <span class="what">
              <span class="name">{{ o.name }}</span>
              <span class="desc">{{ o.desc }}</span>
            </span>
            <span class="cost">
              <span class="price">{{ o.price }}</span>
              <span class="per">{{ o.per }}</span>
            </span>
          </button>
        }
      </div>

      @if (isPlan() && w.pix) {
        <div class="methods" role="radiogroup" aria-label="Forma de pagamento">
          <button
            type="button"
            role="radio"
            [class.on]="method() === 'card'"
            [attr.aria-checked]="method() === 'card'"
            (click)="method.set('card')"
          >
            Cartão <small>renova todo mês</small>
          </button>
          <button
            type="button"
            role="radio"
            [class.on]="method() === 'pix'"
            [attr.aria-checked]="method() === 'pix'"
            (click)="method.set('pix')"
          >
            Pix <small>um mês por vez</small>
          </button>
        </div>
      }

      @if (problem(); as p) {
        <p class="problem" role="alert">{{ p }}</p>
      }

      <button type="button" class="pay" [disabled]="busy() || !selected()" (click)="pay()">
        {{ busy() ? 'Abrindo o pagamento…' : payLabel() }}
      </button>
      <p class="trust">
        <svg
          aria-hidden="true"
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <rect x="4" y="11" width="16" height="10" rx="2" />
          <path d="M8 11V7a4 4 0 0 1 8 0v4" />
        </svg>
        Pagamento seguro pelo Asaas.
        {{ isPlan() ? 'Cancele quando quiser.' : 'Créditos comprados não expiram.' }}
      </p>
    } @else {
      <p class="loading">Carregando os planos…</p>
    }
  `,
})
export class PlanPicker {
  private readonly credits = inject(Credits);

  readonly reason = input<PickerReason>('ai');
  readonly mode = input<PickerMode>('plans');
  /** Plano escolhido antes (na landing): vem marcado. */
  readonly preferred = input<string | null>(null);

  protected readonly wallet = this.credits.wallet;
  protected readonly selected = signal('');
  protected readonly method = signal<'card' | 'pix'>('card');
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);

  protected readonly options = computed<Option[]>(() => {
    const w = this.wallet();
    if (!w) return [];
    const rank = { gratis: 0, essencial: 1, ia: 2 } as const;
    const gens = (credits: number) => Math.floor(credits / 8);
    const plans: Option[] = w.plans
      .filter((p) => this.mode() === 'plans' && rank[p.tier] > rank[w.tier])
      .map((p) => ({
        id: p.tier,
        name: p.label,
        desc:
          p.tier === 'ia'
            ? `${p.monthly_credits} créditos por mês (cerca de ${gens(p.monthly_credits)} gerações de 8 cards), chat para tirar dúvidas e baralhos sem limite`
            : `Baralhos sem limite e ${p.monthly_credits} créditos por mês (cerca de ${gens(p.monthly_credits)} gerações de 8 cards)`,
        price: brl(p.price_cents),
        per: 'por mês',
        badge:
          p.tier === 'ia'
            ? '10× a IA do Essencial'
            : this.reason() === 'decks'
              ? 'Mais em conta'
              : '',
        plan: true,
        subscription: p.subscription,
        oneMonth: p.one_month,
      }));
    // Pacotes só para quem já assina (o servidor também recusa para o
    // grátis), e nunca misturados com os planos.
    const packs = this.mode() === 'packs' && w.tier !== 'gratis' ? w.packs : [];
    return [
      ...plans,
      ...packs.map((pack) => ({
        id: pack.product,
        name: `+${pack.credits} créditos`,
        desc: `Sem mensalidade. Não expiram. Cerca de ${gens(pack.credits)} gerações de 8 cards.`,
        price: brl(pack.price_cents),
        per: 'uma vez',
        badge: '',
        plan: false,
        subscription: pack.product as Product,
        oneMonth: pack.product as Product,
      })),
    ];
  });

  protected readonly current = computed(() => this.options().find((o) => o.id === this.selected()));
  protected readonly isPlan = computed(() => !!this.current()?.plan);
  protected readonly payLabel = computed(() => {
    const o = this.current();
    if (!o) return 'Escolha uma opção';
    if (!o.plan) return `Comprar ${o.name} por ${o.price}`;
    return this.method() === 'pix' && this.wallet()?.pix
      ? `Pagar 1 mês de ${o.name} no Pix · ${o.price}`
      : `Assinar ${o.name} · ${o.price}/mês`;
  });

  constructor() {
    void this.credits.refresh();
    // Já vem uma opção marcada: a que a pessoa escolheu antes, ou a que
    // resolve o que ela quis agora (mais baralhos → Essencial; IA → Com IA).
    effect(() => {
      const options = this.options();
      if (!options.length) return;
      if (options.some((o) => o.id === this.selected())) return;
      const prefer = this.preferred() ?? (this.reason() === 'decks' ? 'essencial' : 'ia');
      this.selected.set((options.find((o) => o.id === prefer) ?? options[0]).id);
    });
  }

  protected async pay(): Promise<void> {
    const o = this.current();
    if (!o || this.busy()) return;
    const product =
      o.plan && this.method() === 'pix' && this.wallet()?.pix ? o.oneMonth : o.subscription;
    this.busy.set(true);
    this.problem.set(null);
    try {
      const { link } = await this.credits.checkout(product);
      try {
        sessionStorage.setItem(RETURN_KEY, location.pathname);
      } catch {
        /* sem armazenamento: a carteira oferece voltar para Hoje */
      }
      window.location.href = link;
    } catch (e) {
      this.busy.set(false);
      this.problem.set(
        e instanceof Offline
          ? 'Sem conexão com o servidor. Tente de novo.'
          : e instanceof ApiError && e.status === 503
            ? 'Os pagamentos estão indisponíveis agora. Tente em alguns minutos.'
            : 'Não consegui abrir o pagamento. Tente de novo.',
      );
    }
  }
}

/** Onde voltar depois de pagar (e esquecer). */
export function takeReturnPath(): string | null {
  try {
    const path = sessionStorage.getItem(RETURN_KEY);
    sessionStorage.removeItem(RETURN_KEY);
    return path && path.startsWith('/') && path !== '/carteira' ? path : null;
  } catch {
    return null;
  }
}
