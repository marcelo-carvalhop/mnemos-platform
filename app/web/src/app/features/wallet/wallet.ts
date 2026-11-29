import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
  type OnDestroy,
} from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Credits } from '../../core/credits';
import { PlanPicker, takeReturnPath } from '../paywall/plan-picker';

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
  imports: [RouterLink, PlanPicker],
  styleUrl: './wallet.css',
  template: `
    <h1>Carteira de IA</h1>
    <p class="lede">Seu plano e os créditos que a IA usa para escrever cards e tirar dúvidas.</p>

    @if (paying(); as state) {
      <div class="banner" [class.ok]="state === 'paid'" role="status">
        @switch (state) {
          @case ('paid') {
            <span>Pagamento confirmado. Já está tudo liberado na sua conta.</span>
            @if (returnPath(); as back) {
              <a class="banner-link" [routerLink]="back">Continuar de onde parei</a>
            }
          }
          @case ('pending') {
            <span>Esperando a confirmação do pagamento. Costuma levar alguns segundos.</span>
          }
          @default {
            <span>O pagamento não foi concluído. Nada foi cobrado.</span>
          }
        }
      </div>
    }

    @if (wallet(); as w) {
      <section class="status">
        <article class="card now">
          <p class="eyebrow mn-mono">Seu plano</p>
          <p class="plan-title">
            {{ tierName() }}
            @if (courtesy()) {
              <span class="chip">cortesia</span>
            }
          </p>
          <ul class="facts">
            @switch (w.tier) {
              @case ('gratis') {
                <li>Até {{ w.deck_limit }} baralhos</li>
                <li>{{ w.plan_total }} créditos de IA por mês, para gerar de um assunto</li>
              }
              @case ('essencial') {
                <li>Baralhos sem limite</li>
                <li>{{ w.plan_total }} créditos de IA por mês</li>
                @if (paidUntil(w.essential_until); as until) {
                  <li>Pago até {{ until }}</li>
                }
              }
              @default {
                <li>Baralhos sem limite</li>
                <li>{{ w.plan_total }} créditos de IA por mês e chat</li>
                @if (courtesy()) {
                  <li>Sem pagar, por ser dos primeiros</li>
                } @else if (paidUntil(w.plan_until); as until) {
                  <li>Pago até {{ until }}</li>
                }
              }
            }
          </ul>
        </article>

        <article class="card balance">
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
              <span
                ><strong>{{ w.plan_left }}</strong> de {{ w.plan_total }} do mês · renovam em
                {{ renewal() }}</span
              >
              @if (w.extra_left > 0) {
                <span
                  ><strong>{{ w.extra_left }}</strong> comprados, sem validade</span
                >
              }
            </p>
          } @else {
            <p class="split">
              @if (w.extra_left > 0) {
                Créditos comprados, sem validade.
              } @else {
                A IA está nos planos Essencial e Com IA.
              }
            </p>
          }
        </article>
      </section>

      @if (w.subscription_product) {
        <section class="block">
          <h2>Sua assinatura</h2>
          @if (w.subscription_renews) {
            <p class="note">
              {{ subscriptionName() }}, renova todo mês no cartão. Próxima cobrança em
              {{ subscriptionUntil() }}.
            </p>
            @if (confirmCancel()) {
              <div class="confirm-cancel" role="alertdialog" aria-label="Cancelar renovação">
                <p>
                  Você continua com o {{ subscriptionName() }} até
                  <strong>{{ subscriptionUntil() }}</strong> e não será cobrado de novo.
                </p>
                @if (cancelProblem(); as p) {
                  <p class="problem" role="alert">{{ p }}</p>
                }
                <div class="plan-actions">
                  <button type="button" class="secondary" (click)="confirmCancel.set(false)">
                    Manter assinatura
                  </button>
                  <button type="button" [disabled]="canceling()" (click)="cancel()">
                    {{ canceling() ? 'Cancelando…' : 'Cancelar renovação' }}
                  </button>
                </div>
              </div>
            } @else {
              <button type="button" class="link-button" (click)="confirmCancel.set(true)">
                Cancelar renovação
              </button>
            }
          } @else {
            <p class="note">
              Renovação cancelada. Seu {{ subscriptionName() }} vale até
              <strong>{{ subscriptionUntil() }}</strong
              >, e nada mais será cobrado. Para continuar depois, é só assinar de novo.
            </p>
          }
        </section>
      }

      @if (w.tier !== 'gratis') {
        <section class="block upgrade">
          <h2>Abastecer a carteira</h2>
          <p class="note">
            Créditos a mais para quando os do mês acabarem. Não expiram e só são usados depois dos
            do plano.
          </p>
          <div class="picker">
            <app-plan-picker class="cards" reason="wallet" mode="packs" />
          </div>
        </section>
      }

      @if (w.tier !== 'ia') {
        <section class="block upgrade" id="planos">
          <h2>{{ w.tier === 'gratis' ? 'Escolha seu plano' : 'Mais IA todo mês' }}</h2>
          <p class="note">
            {{
              w.tier === 'gratis'
                ? 'Baralhos sem limite e IA todo mês. Cancele quando quiser.'
                : 'O Com IA tem 10 vezes mais créditos que o Essencial, e o chat para tirar dúvidas.'
            }}
          </p>
          @if (chosenName(); as name) {
            <p class="banner ok" role="status">
              <span
                >Falta só o pagamento do plano <strong>{{ name }}</strong
                >. Já deixei ele marcado.</span
              >
            </p>
          }
          <div class="picker">
            <app-plan-picker class="cards" reason="wallet" mode="plans" [preferred]="chosenTier" />
          </div>
        </section>
      }

      <section class="block">
        <h2>Quanto custa cada coisa</h2>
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
  private readonly params = inject(ActivatedRoute).snapshot.queryParamMap;
  protected readonly wallet = this.credits.wallet;
  protected readonly paying = signal<'pending' | 'paid' | 'failed' | null>(null);
  /** Para onde voltar depois de pagar (o /criar, se veio do paywall). */
  protected readonly returnPath = signal<string | null>(null);
  /** O plano escolhido na landing, que já vem marcado. */
  protected readonly chosenTier = this.params.get('plano');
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
  protected readonly chosenName = computed(() => {
    const w = this.wallet();
    if (!w || !this.chosenTier) return null;
    const rank = { gratis: 0, essencial: 1, ia: 2 } as const;
    const plan = w.plans.find((p) => p.tier === this.chosenTier);
    return plan && rank[plan.tier] > rank[w.tier] ? plan.label : null;
  });

  protected readonly confirmCancel = signal(false);
  protected readonly canceling = signal(false);
  protected readonly cancelProblem = signal<string | null>(null);
  protected readonly subscriptionName = computed(() =>
    this.wallet()?.subscription_product === 'essential' ? 'plano Essencial' : 'plano Com IA',
  );
  protected readonly subscriptionUntil = computed(() => {
    const w = this.wallet();
    const until = w?.subscription_product === 'essential' ? w.essential_until : w?.plan_until;
    return until ? new Date(until).toLocaleDateString('pt-BR') : '';
  });

  protected async cancel(): Promise<void> {
    if (this.canceling()) return;
    this.canceling.set(true);
    this.cancelProblem.set(null);
    try {
      await this.credits.cancelRenewal();
      this.confirmCancel.set(false);
    } catch {
      this.cancelProblem.set('Não consegui cancelar agora. Tente de novo em instantes.');
    } finally {
      this.canceling.set(false);
    }
  }

  protected paidUntil(until: string | null): string | null {
    if (!until) return null;
    const d = new Date(until);
    if (d.getFullYear() > 2090 || d <= new Date()) return null;
    return d.toLocaleDateString('pt-BR');
  }

  constructor() {
    void this.credits.refresh();
    const paymentId = this.params.get('pagamento');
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
        this.returnPath.set(takeReturnPath());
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
