import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
  type OnDestroy,
} from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { ApiError, Offline } from '../../core/api';
import { Credits, brl, type Product } from '../../core/credits';

/**
 * Carteira de IA (`/carteira`).
 *
 * Feita para quem nunca pensou em "tokens": um número de créditos, o que
 * cada coisa custa em créditos, quando renova, e onde comprar mais. O
 * extrato mostra para onde foram, com o nome do assunto, não com códigos.
 */
@Component({
  selector: 'app-wallet',
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './wallet.css',
  template: `
    <h1>Carteira de IA</h1>
    <p class="lede">Os créditos que a IA usa para escrever cards e responder suas dúvidas.</p>

    @if (paying(); as state) {
      <p class="banner" [class.ok]="state === 'paid'" role="status">
        @switch (state) {
          @case ('paid') {
            Pagamento confirmado. Seus créditos já estão na carteira.
          }
          @case ('pending') {
            Esperando a confirmação do pagamento. Costuma levar alguns segundos.
          }
          @default {
            O pagamento não foi concluído. Nada foi cobrado.
          }
        }
      </p>
    }

    @if (wallet(); as w) {
      <section class="balance">
        <p class="eyebrow mn-mono">Você tem</p>
        <p class="total">
          <span class="n">{{ w.total_left }}</span>
          <span class="unit">{{ w.total_left === 1 ? 'crédito' : 'créditos' }}</span>
        </p>
        @if (w.has_plan) {
          <div class="bar" aria-hidden="true">
            <span [style.width.%]="planFill()"></span>
          </div>
          <p class="split">
            <span>
              <strong>{{ w.plan_left }}</strong> de {{ w.plan_total }} do plano deste mês · renovam
              em
              {{ renewal() }}
            </span>
            @if (w.extra_left > 0) {
              <span
                ><strong>{{ w.extra_left }}</strong> comprados, sem validade</span
              >
            }
          </p>
        } @else {
          <p class="split">
            No plano grátis a IA funciona com créditos comprados, que não expiram.
          </p>
        }
        @if (w.total_left === 0 && w.has_plan) {
          <p class="empty">
            Seus créditos acabaram. A IA volta em {{ renewal() }}, ou na hora, se você comprar mais
            abaixo. Estudar e escrever cards continuam livres.
          </p>
        }
      </section>

      <section class="block">
        <h2>Seu plano</h2>
        <p class="note">
          <strong>{{ tierName() }}</strong>
          @switch (w.tier) {
            @case ('gratis') {
              · até {{ w.deck_limit }} baralhos. A IA funciona com créditos comprados.
            }
            @case ('essencial') {
              · baralhos ilimitados e {{ w.plan_total }} créditos de IA por mês{{
                untilText(w.essential_until)
              }}.
            }
            @default {
              @if (courtesy()) {
                · de cortesia, sem pagar: {{ w.plan_total }} créditos de IA por mês.
              } @else {
                · {{ w.plan_total }} créditos de IA por mês{{ untilText(w.plan_until) }}.
              }
            }
          }
        </p>
        @if (chosenOffer(); as plan) {
          <p class="banner ok" role="status">
            Falta só o pagamento do plano <strong>{{ plan.label }}</strong
            >. Escolha cartão (renova todo mês) ou Pix (um mês).
          </p>
        }
        @if (offers().length) {
          <div class="plans">
            @for (plan of offers(); track plan.tier) {
              <article class="plan" [class.chosen]="chosenOffer()?.tier === plan.tier">
                <p class="plan-name">{{ plan.label }}</p>
                <p class="price">{{ brl(plan.price_cents) }}<span class="per">/mês</span></p>
                <ul>
                  <li>Baralhos ilimitados</li>
                  <li>{{ plan.monthly_credits }} créditos de IA por mês</li>
                  <li>Celular, computador e terminal e-ink</li>
                </ul>
                <div class="plan-actions">
                  <button
                    type="button"
                    [disabled]="busy() !== null"
                    (click)="buy(plan.subscription)"
                  >
                    {{ busy() === plan.subscription ? 'Abrindo…' : 'Assinar no cartão' }}
                  </button>
                  @if (w.pix) {
                    <button
                      type="button"
                      class="secondary"
                      [disabled]="busy() !== null"
                      (click)="buy(plan.one_month)"
                    >
                      {{ busy() === plan.one_month ? 'Abrindo…' : 'Pagar 1 mês no Pix' }}
                    </button>
                  }
                </div>
              </article>
            }
          </div>
          <p class="note">A assinatura renova sozinha todo mês. Cancele quando quiser.</p>
        }
      </section>

      <section class="block">
        <h2>Quanto custa</h2>
        <ul class="costs">
          <li><span>Cada card que a IA escreve</span><b>1 crédito</b></li>
          <li>
            <span>Ler um PDF ou foto</span><b>+1 a cada {{ w.costs.pages_per_credit }} páginas</b>
          </li>
          <li><span>Cada pergunta no chat da IA</span><b>1 crédito</b></li>
          <li><span>A conversa antes de gerar, sobre o PDF ou foto</span><b>grátis</b></li>
          <li><span>Uma geração que falha</span><b>não cobra</b></li>
        </ul>
        <p class="note">Exemplo: 12 cards sobre um assunto usam 12 créditos.</p>
      </section>

      <section class="block">
        <h2>Mais créditos</h2>
        <p class="note">Créditos comprados não expiram e só são usados depois dos do plano.</p>
        <div class="packs">
          @for (pack of w.packs; track pack.product) {
            <article class="pack">
              <p class="credits">+{{ pack.credits }}</p>
              <p class="price">{{ brl(pack.price_cents) }}</p>
              <button type="button" [disabled]="busy() !== null" (click)="buy(pack.product)">
                {{ busy() === pack.product ? 'Abrindo…' : 'Comprar' }}
              </button>
            </article>
          }
        </div>
        <p class="note">
          Pagamento {{ w.pix ? 'por Pix ou cartão' : 'no cartão' }}, na página segura do Asaas.
        </p>
      </section>

      @if (problem(); as message) {
        <p class="problem" role="alert">{{ message }}</p>
      }

      <section class="block">
        <h2>Extrato</h2>
        @if (w.history.length === 0) {
          <p class="note">Nada por aqui ainda. Quando a IA trabalhar para você, aparece aqui.</p>
        } @else {
          <ul class="history">
            @for (line of w.history; track $index) {
              <li>
                <span class="when mn-mono">{{ when(line.at) }}</span>
                <span class="what">
                  {{ label(line.kind) }}
                  @if (line.note) {
                    <em>· {{ line.note }}</em>
                  }
                  @if (line.pending) {
                    <em class="pending">· em andamento</em>
                  }
                </span>
                <b [class.plus]="line.amount > 0"
                  >{{ line.amount > 0 ? '+' : '' }}{{ line.amount }}</b
                >
              </li>
            }
          </ul>
        }
      </section>
    } @else {
      <p class="note">Carregando sua carteira…</p>
    }
  `,
})
export class WalletPage implements OnDestroy {
  private readonly credits = inject(Credits);
  private readonly router = inject(Router);
  protected readonly wallet = this.credits.wallet;
  protected readonly busy = signal<Product | null>(null);
  protected readonly problem = signal<string | null>(null);
  protected readonly paying = signal<'pending' | 'paid' | 'failed' | null>(null);
  protected readonly brl = brl;
  private poll: ReturnType<typeof setTimeout> | null = null;

  protected readonly planFill = computed(() => {
    const w = this.wallet();
    return w && w.plan_total ? (w.plan_left / w.plan_total) * 100 : 0;
  });
  protected readonly renewal = computed(() => {
    const w = this.wallet();
    if (!w) return '';
    const d = new Date(`${w.renews_on}T12:00:00`);
    return d.toLocaleDateString('pt-BR', { day: 'numeric', month: 'long' }).replace(/^1 /, '1º ');
  });
  /** Com IA sem ter pago: a cortesia de quem já usava o Mnemos antes dos planos. */
  protected readonly courtesy = computed(() => {
    const w = this.wallet();
    if (!w || w.tier !== 'ia') return false;
    const paid = w.plan_until && new Date(w.plan_until) > new Date();
    return !paid && !!w.complimentary_until && new Date(w.complimentary_until) > new Date();
  });
  protected readonly tierName = computed(() => {
    const tier = this.wallet()?.tier;
    return tier === 'ia' ? 'Com IA' : tier === 'essencial' ? 'Essencial' : 'Grátis';
  });
  /** Só o que é um passo acima do plano de agora; o escolhido na landing primeiro. */
  protected readonly offers = computed(() => {
    const w = this.wallet();
    if (!w) return [];
    const rank = { gratis: 0, essencial: 1, ia: 2 } as const;
    const up = w.plans.filter((p) => rank[p.tier] > rank[w.tier]);
    const chosen = this.chosenTier;
    return chosen
      ? [...up.filter((p) => p.tier === chosen), ...up.filter((p) => p.tier !== chosen)]
      : up;
  });
  private readonly chosenTier = inject(ActivatedRoute).snapshot.queryParamMap.get('plano');
  protected readonly chosenOffer = computed(
    () => this.offers().find((p) => p.tier === this.chosenTier) ?? null,
  );

  protected untilText(until: string | null): string {
    if (!until) return '';
    const d = new Date(until);
    if (d.getFullYear() > 2090 || d <= new Date()) return '';
    return `, pago até ${d.toLocaleDateString('pt-BR')}`;
  }

  constructor() {
    void this.credits.refresh();
    const paymentId = inject(ActivatedRoute).snapshot.queryParamMap.get('pagamento');
    if (paymentId) {
      this.paying.set('pending');
      void this.watch(paymentId, 0);
    }
  }

  /** Volta do Asaas: espera o aviso do pagamento (não basta ter voltado). */
  private async watch(id: string, attempt: number): Promise<void> {
    try {
      const status = await this.credits.checkoutStatus(id);
      if (status.status === 'paid') {
        this.paying.set('paid');
        await this.credits.refresh();
        void this.router.navigate([], { queryParams: {}, replaceUrl: true });
        return;
      }
      if (status.status !== 'pending') {
        this.paying.set('failed');
        return;
      }
    } catch {
      /* rede oscilou: tenta de novo */
    }
    if (attempt < 40) this.poll = setTimeout(() => void this.watch(id, attempt + 1), 3000);
  }

  protected async buy(product: Product): Promise<void> {
    this.busy.set(product);
    this.problem.set(null);
    try {
      const { link } = await this.credits.checkout(product);
      window.location.href = link;
    } catch (e) {
      this.busy.set(null);
      this.problem.set(
        e instanceof Offline
          ? 'Sem conexão com o servidor. Tente de novo.'
          : e instanceof ApiError && e.status === 503
            ? 'Os pagamentos estão indisponíveis agora. Tente mais tarde.'
            : 'Não consegui abrir o pagamento. Tente de novo.',
      );
    }
  }

  protected label(kind: string): string {
    if (kind === 'generation') return 'Cards gerados';
    if (kind === 'chat') return 'Pergunta à IA';
    if (kind === 'purchase') return 'Créditos comprados';
    if (kind === 'refund') return 'Reembolso';
    if (kind === 'adjustment') return 'Créditos devolvidos';
    return 'Ajuste';
  }

  protected when(at: string): string {
    const d = new Date(at);
    const today = new Date();
    const sameDay = d.toDateString() === today.toDateString();
    return sameDay
      ? `hoje ${d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}`
      : d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  }

  ngOnDestroy(): void {
    if (this.poll) clearTimeout(this.poll);
  }
}
