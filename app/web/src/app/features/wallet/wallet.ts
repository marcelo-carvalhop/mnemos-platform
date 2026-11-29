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
          <p class="split">Sua conta ainda não tem o plano com IA.</p>
        }
        @if (w.total_left === 0 && w.has_plan) {
          <p class="empty">
            Seus créditos acabaram. A IA volta em {{ renewal() }}, ou na hora, se você comprar mais
            abaixo. Estudar e escrever cards continuam livres.
          </p>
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

      <section class="block">
        <h2>Plano com IA</h2>
        @if (inBeta()) {
          <p class="note">
            Você está no beta: o plano com IA está incluído, com {{ w.plan_total }} créditos por
            mês. Depois do beta, ele custa {{ brl(w.plan_price_cents) }} por mês.
          </p>
        } @else if (planActive()) {
          <p class="note">Plano ativo até {{ planUntil() }}.</p>
        } @else {
          <p class="note">
            {{ brl(w.plan_price_cents) }} por mês, com 500 créditos de IA todo mês.
          </p>
          <div class="plan-actions">
            <button type="button" [disabled]="busy() !== null" (click)="buy('plan')">
              Assinar no cartão
            </button>
            @if (w.pix) {
              <button
                type="button"
                class="secondary"
                [disabled]="busy() !== null"
                (click)="buy('plan_month')"
              >
                Pagar 1 mês no Pix
              </button>
            }
          </div>
        }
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
  protected readonly planActive = computed(() => {
    const until = this.wallet()?.plan_until;
    return !!until && new Date(until) > new Date();
  });
  protected readonly inBeta = computed(() => !!this.wallet()?.has_plan && !this.planActive());
  protected readonly planUntil = computed(() => {
    const until = this.wallet()?.plan_until;
    return until ? new Date(until).toLocaleDateString('pt-BR') : '';
  });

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
