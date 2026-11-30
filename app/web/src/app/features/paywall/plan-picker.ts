import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { ApiError, Offline } from '../../core/api';
import {
  Credits,
  brl,
  couponProblem,
  type CouponOffer,
  type PixCharge,
  type Product,
} from '../../core/credits';

export type PickerReason = 'ai' | 'credits' | 'decks' | 'wallet';
/** Planos (para quem quer assinar ou subir) ou pacotes (para quem já assina). */
export type PickerMode = 'plans' | 'packs';

/** Onde a pessoa estava, para voltar depois de pagar. */
const RETURN_KEY = 'mnemos.after-payment';

type Step = 'choose' | 'profile' | 'pix' | 'done';

interface Option {
  id: string;
  name: string;
  desc: string;
  price: string;
  /** O preço cheio, riscado, quando um cupom vale. */
  was: string;
  per: string;
  badge: string;
  plan: boolean;
  subscription: Product;
  oneMonth: Product;
}

/**
 * Escolher e pagar num lugar só: os planos acima do atual ou os pacotes de
 * créditos, a forma de pagar (cartão ou Pix) e um botão. Nome e CPF são
 * pedidos uma vez e guardados; o Pix aparece aqui mesmo (QR e "copia e cola")
 * e o cartão vai para a fatura do Asaas, que já vem com o comprador.
 * Usado no paywall e na Carteira.
 */
@Component({
  selector: 'app-plan-picker',
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './plan-picker.css',
  template: `
    @if (step() === 'profile') {
      <button type="button" class="back" (click)="backToChoose()">‹ Voltar</button>
      <p class="kicker">{{ summary() }}</p>
      <p class="lead">
        O Asaas pede nome e CPF para emitir a cobrança. A gente guarda e não pergunta de novo.
      </p>
      <form class="profile" (submit)="saveProfile($event)">
        <label>
          <span>Nome completo</span>
          <input
            name="name"
            autocomplete="name"
            [value]="name()"
            (input)="typeName($event)"
            required
          />
        </label>
        <label>
          <span>CPF</span>
          <input
            name="cpf"
            inputmode="numeric"
            placeholder="000.000.000-00"
            [value]="cpf()"
            (input)="typeCpf($event)"
            required
          />
        </label>
        <p class="hint">O e-mail já vem da sua conta. Sem endereço, sem telefone.</p>
        @if (problem(); as p) {
          <p class="problem" role="alert">{{ p }}</p>
        }
        <button type="submit" class="pay" [disabled]="busy()">
          {{ busy() ? 'Um instante…' : usePix() ? 'Gerar o Pix' : 'Ir para o pagamento' }}
        </button>
      </form>
      @if (!usePix()) {
        <p class="trust">O cartão você digita na página segura do Asaas, já com seus dados.</p>
      }
    } @else if (step() === 'pix' && pix(); as charge) {
      <p class="kicker">{{ summary() }}</p>
      <img class="qr" [src]="'data:image/png;base64,' + charge.qr_png" alt="QR do Pix" />
      <p class="lead center">Abra o app do seu banco e pague com o QR, ou copie o código.</p>
      <button type="button" class="pay ghost" (click)="copyPix(charge.payload)">
        {{ copied() ? 'Código copiado' : 'Copiar código Pix' }}
      </button>
      @if (problem(); as p) {
        <p class="problem" role="alert">{{ p }}</p>
      }
      <p class="waiting" role="status">
        <span class="spin" aria-hidden="true"></span>
        Esperando o pagamento. Assim que o banco confirmar, a gente libera.
      </p>
      <button type="button" class="back center" (click)="backToChoose()">
        Escolher outra forma
      </button>
    } @else if (step() === 'done') {
      <div class="done" role="status">
        <span class="check" aria-hidden="true">
          <svg
            width="26"
            height="26"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2.5"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M5 12.5l4.5 4.5L19 7.5" />
          </svg>
        </span>
        <p class="done-title">{{ doneTitle() }}</p>
        <p class="lead center">{{ doneText() }}</p>
      </div>
      <button type="button" class="pay" (click)="finish()">Continuar</button>
    } @else if (wallet(); as w) {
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
              @if (o.was) {
                <s class="was">{{ o.was }}</s>
              }
              <span class="price">{{ o.price }}</span>
              <span class="per">{{ o.per }}</span>
            </span>
          </button>
        }
      </div>

      @if (mode() === 'plans') {
        <div class="coupon">
          @if (w.coupon; as mine) {
            <p class="coupon-on">
              Preço do cupom <b>{{ mine.code }}</b> até {{ day(mine.until) }}.
            </p>
          } @else if (coupon(); as c) {
            <p class="coupon-on">
              <span
                >Cupom <b>{{ c.code }}</b> aplicado. {{ couponNote() }}</span
              >
              <button type="button" class="link" (click)="removeCoupon()">Remover</button>
            </p>
          } @else if (couponOpen()) {
            <form class="coupon-form" (submit)="applyCoupon($event)">
              <input
                id="coupon-code"
                name="coupon"
                autocomplete="off"
                autocapitalize="characters"
                spellcheck="false"
                placeholder="Código do cupom"
                aria-label="Código do cupom"
                [value]="couponInput()"
                (input)="typeCoupon($event)"
              />
              <button
                type="submit"
                class="apply"
                [disabled]="couponBusy() || !couponInput().trim()"
              >
                {{ couponBusy() ? 'Conferindo…' : 'Aplicar' }}
              </button>
            </form>
            @if (couponError(); as ce) {
              <p class="problem" role="alert">{{ ce }}</p>
            }
          } @else {
            <button type="button" class="link" (click)="couponOpen.set(true)">Tem um cupom?</button>
          }
        </div>
      }

      @if (w.pix) {
        <div class="methods" role="radiogroup" aria-label="Forma de pagamento">
          <button
            type="button"
            role="radio"
            [class.on]="method() === 'card'"
            [attr.aria-checked]="method() === 'card'"
            (click)="method.set('card')"
          >
            Cartão <small>{{ isPlan() ? 'renova todo mês' : 'pagamento único' }}</small>
          </button>
          <button
            type="button"
            role="radio"
            [class.on]="method() === 'pix'"
            [attr.aria-checked]="method() === 'pix'"
            (click)="method.set('pix')"
          >
            Pix <small>{{ isPlan() ? 'um mês por vez' : 'na hora' }}</small>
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
  private readonly destroyRef = inject(DestroyRef);

  readonly reason = input<PickerReason>('ai');
  readonly mode = input<PickerMode>('plans');
  /** Plano escolhido antes (na landing): vem marcado. */
  readonly preferred = input<string | null>(null);
  /** Pago no Pix aqui mesmo: quem abriu o seletor decide o que vem depois. */
  readonly paid = output<void>();

  protected readonly wallet = this.credits.wallet;
  protected readonly step = signal<Step>('choose');
  protected readonly selected = signal('');
  protected readonly method = signal<'card' | 'pix'>('card');
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);
  protected readonly name = signal('');
  protected readonly cpf = signal('');
  protected readonly pix = signal<PixCharge | null>(null);
  protected readonly copied = signal(false);
  /** O cupom aplicado nesta compra (digitado, ou a promoção do site). */
  protected readonly coupon = signal<CouponOffer | null>(null);
  protected readonly couponOpen = signal(false);
  protected readonly couponInput = signal('');
  protected readonly couponBusy = signal(false);
  protected readonly couponError = signal<string | null>(null);
  /** null: ainda não perguntou ao servidor se nome e CPF estão guardados. */
  private profileReady: boolean | null = null;
  private poll: ReturnType<typeof setInterval> | null = null;

  protected readonly options = computed<Option[]>(() => {
    const w = this.wallet();
    if (!w) return [];
    const rank = { gratis: 0, essencial: 1, ia: 2 } as const;
    const promo = this.coupon();
    const plans: Option[] = w.plans
      .filter((p) => this.mode() === 'plans' && rank[p.tier] > rank[w.tier])
      .map((p) => {
        const off =
          p.your_price_cents ?? promo?.plans.find((x) => x.tier === p.tier)?.price_cents ?? null;
        const cents = off !== null && off < p.price_cents ? off : p.price_cents;
        return {
          id: p.tier,
          name: p.label,
          desc:
            p.tier === 'ia'
              ? `${p.monthly_credits.toLocaleString('pt-BR')} créditos de IA por mês, chat para tirar dúvidas e baralhos sem limite`
              : `Baralhos sem limite e ${p.monthly_credits} créditos de IA por mês`,
          price: brl(cents),
          was: cents < p.price_cents ? brl(p.price_cents) : '',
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
        };
      });
    // Pacotes só para quem já assina (o servidor também recusa para o
    // grátis), e nunca misturados com os planos.
    const packs = this.mode() === 'packs' && w.tier !== 'gratis' ? w.packs : [];
    return [
      ...plans,
      ...packs.map((pack) => ({
        id: pack.product,
        name: `+${pack.credits} créditos`,
        desc: 'Sem mensalidade. Não expiram.',
        price: brl(pack.price_cents),
        was: '',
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
  protected readonly usePix = computed(() => this.method() === 'pix' && !!this.wallet()?.pix);
  protected readonly payLabel = computed(() => {
    const o = this.current();
    if (!o) return 'Escolha uma opção';
    if (!o.plan) return `Comprar ${o.name} por ${o.price}`;
    return this.usePix()
      ? `Pagar 1 mês de ${o.name} no Pix · ${o.price}`
      : `Assinar ${o.name} · ${o.price}/mês`;
  });
  /** "Com IA · 1 mês · R$ 29,90 · Pix". */
  protected readonly summary = computed(() => {
    const o = this.current();
    if (!o) return '';
    const what = o.plan && this.usePix() ? `${o.name} · 1 mês` : o.name;
    return `${what} · ${o.price} · ${this.usePix() ? 'Pix' : 'Cartão'}`;
  });
  /** "R$ 29,90/mês por 6 meses, depois R$ 39,90." para o plano marcado. */
  protected readonly couponNote = computed(() => {
    const c = this.coupon();
    const plan = c?.plans.find((x) => x.tier === this.selected());
    if (!c || !plan) return c ? `Preço promocional por ${c.months} meses.` : '';
    const months = c.months === 1 ? '1 mês' : `${c.months} meses`;
    return `${brl(plan.price_cents)}/mês por ${months}, depois ${brl(plan.list_price_cents)}.`;
  });
  protected readonly doneTitle = computed(() => {
    const o = this.current();
    if (!o) return 'Pagamento confirmado';
    return o.plan ? `${o.name} ativo` : `${o.name} na sua carteira`;
  });
  protected readonly doneText = computed(() => {
    const w = this.wallet();
    if (this.current()?.plan && w) {
      const total = w.plan_total.toLocaleString('pt-BR');
      return `Pagamento confirmado. Você tem ${total} créditos de IA este mês e baralhos sem limite.`;
    }
    return 'Pagamento confirmado. Os créditos já estão no seu saldo e não expiram.';
  });

  constructor() {
    void this.credits.refresh();
    this.destroyRef.onDestroy(() => this.stopPolling());
    // A promoção do site já vem aplicada: ninguém precisa redigitar o código.
    void this.credits.promo().then((promo) => {
      if (promo && this.mode() === 'plans' && !this.coupon()) this.coupon.set(promo);
    });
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
    if (!this.current() || this.busy()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      if (this.profileReady === null) {
        const profile = await this.credits.profile();
        this.profileReady = profile.ready;
      }
      // Sem nome e CPF guardados: pede uma vez antes de cobrar.
      if (!this.profileReady) {
        this.busy.set(false);
        this.step.set('profile');
        return;
      }
      await this.charge();
    } catch (e) {
      this.fail(e);
    }
  }

  protected async saveProfile(event: Event): Promise<void> {
    event.preventDefault();
    if (this.busy()) return;
    const name = this.name().replace(/\s+/g, ' ').trim();
    const digits = this.cpf().replace(/\D/g, '');
    if (!name.includes(' ')) {
      this.problem.set('Escreva o nome completo, como no documento.');
      return;
    }
    if (digits.length !== 11) {
      this.problem.set('O CPF tem 11 números.');
      return;
    }
    this.busy.set(true);
    this.problem.set(null);
    try {
      await this.credits.saveProfile(name, digits);
      this.profileReady = true;
      await this.charge();
    } catch (e) {
      this.fail(e);
    }
  }

  protected typeName(event: Event): void {
    this.name.set((event.target as HTMLInputElement).value);
  }

  /** Põe pontos e traço enquanto a pessoa digita: 000.000.000-00. */
  protected typeCpf(event: Event): void {
    const field = event.target as HTMLInputElement;
    const d = field.value.replace(/\D/g, '').slice(0, 11);
    let masked = d.slice(0, 3);
    if (d.length > 3) masked += `.${d.slice(3, 6)}`;
    if (d.length > 6) masked += `.${d.slice(6, 9)}`;
    if (d.length > 9) masked += `-${d.slice(9)}`;
    field.value = masked;
    this.cpf.set(masked);
  }

  protected async copyPix(payload: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(payload);
      this.copied.set(true);
      setTimeout(() => this.copied.set(false), 2500);
    } catch {
      this.problem.set('Não consegui copiar. Use o QR.');
    }
  }

  protected typeCoupon(event: Event): void {
    this.couponInput.set((event.target as HTMLInputElement).value.toUpperCase());
    this.couponError.set(null);
  }

  protected async applyCoupon(event: Event): Promise<void> {
    event.preventDefault();
    const code = this.couponInput().trim();
    if (!code || this.couponBusy()) return;
    this.couponBusy.set(true);
    this.couponError.set(null);
    try {
      this.coupon.set(await this.credits.checkCoupon(code));
      this.couponOpen.set(false);
    } catch (e) {
      this.couponError.set(
        e instanceof Offline
          ? 'Sem conexão com o servidor. Tente de novo.'
          : couponProblem(e instanceof ApiError ? e.detail : null),
      );
    } finally {
      this.couponBusy.set(false);
    }
  }

  protected removeCoupon(): void {
    this.coupon.set(null);
    this.couponInput.set('');
    this.couponOpen.set(true);
  }

  /** "07/12". */
  protected day(iso: string): string {
    return new Date(iso).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  }

  protected backToChoose(): void {
    this.stopPolling();
    this.pix.set(null);
    this.problem.set(null);
    this.busy.set(false);
    this.step.set('choose');
  }

  protected finish(): void {
    this.step.set('choose');
    this.paid.emit();
  }

  /** Com nome e CPF guardados: Pix aqui mesmo, ou cartão na fatura do Asaas. */
  private async charge(): Promise<void> {
    const o = this.current();
    if (!o) return;
    // O código só vai com os planos; quem já tem o preço do cupom não precisa.
    const code = o.plan && !this.wallet()?.coupon ? (this.coupon()?.code ?? null) : null;
    if (this.usePix()) {
      const charge = await this.credits.startPix(o.plan ? o.oneMonth : o.subscription, code);
      this.pix.set(charge);
      this.busy.set(false);
      this.step.set('pix');
      this.watch(charge.id);
      return;
    }
    const { link } = await this.credits.checkout(o.subscription, code);
    try {
      sessionStorage.setItem(RETURN_KEY, location.pathname);
    } catch {
      /* sem armazenamento: a carteira oferece voltar para Hoje */
    }
    window.location.href = link;
  }

  /** Pergunta a cada 3 s se o banco já confirmou o Pix. */
  private watch(id: string): void {
    this.stopPolling();
    this.poll = setInterval(async () => {
      try {
        const s = await this.credits.checkoutStatus(id);
        if (s.status !== 'paid' || this.poll === null) return;
        this.stopPolling();
        await this.credits.refresh();
        this.pix.set(null);
        this.step.set('done');
      } catch {
        /* sem rede por um instante: tenta na próxima */
      }
    }, 3000);
  }

  private stopPolling(): void {
    if (this.poll) clearInterval(this.poll);
    this.poll = null;
  }

  private fail(e: unknown): void {
    this.busy.set(false);
    if (e instanceof ApiError && e.detail?.startsWith('coupon_')) {
      // O cupom deixou de valer entre aplicar e pagar (expirou, esgotou).
      this.coupon.set(null);
      this.step.set('choose');
      this.problem.set(couponProblem(e.detail));
      return;
    }
    this.problem.set(
      e instanceof Offline
        ? 'Sem conexão com o servidor. Tente de novo.'
        : e instanceof ApiError && e.status === 422
          ? 'Confira o nome e o CPF: os números do CPF não batem.'
          : e instanceof ApiError && e.status === 503
            ? 'Os pagamentos estão indisponíveis agora. Tente em alguns minutos.'
            : 'Não consegui abrir o pagamento. Tente de novo.',
    );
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
