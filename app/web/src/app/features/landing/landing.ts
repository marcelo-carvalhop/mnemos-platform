import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Credits, brl, type CouponOffer } from '../../core/credits';
import { Session } from '../../core/session';

interface Tier {
  id: 'gratis' | 'essencial' | 'ia';
  name: string;
  price: string;
  summary: string;
  /** Embaixo do preço quando não há promoção. */
  note: string;
  query: Record<string, string | number>;
  featured: boolean;
}

/**
 * A landing — uma tela que o aplicativo não tem.
 *
 * Curta de propósito: a promessa, um vídeo de 46 s mostrando o produto de
 * verdade (computador e celular), os planos logo em seguida, e o resto em
 * poucas linhas. Quem chega aqui não sabe o que é repetição espaçada e não
 * deveria precisar saber: o texto fala do resultado, não do algoritmo.
 *
 * Nada de custo por crédito aqui (quanto custa um card, uma página): só o que
 * cada plano dá por mês.
 */
@Component({
  selector: 'app-landing',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  styleUrl: './landing.css',
  templateUrl: './landing.html',
})
export class Landing {
  private readonly session = inject(Session);
  private readonly credits = inject(Credits);
  /** A promoção em destaque (um cupom), enquanto vale. */
  protected readonly promo = signal<CouponOffer | null>(null);

  /** Na dúvida, fala de convite: é o modo de um servidor fechado. */
  protected readonly inviteOnly = signal(true);

  protected readonly ctaShort = computed(() =>
    this.inviteOnly() ? 'Tenho um convite' : 'Criar conta',
  );
  protected readonly ctaLong = computed(() =>
    this.inviteOnly() ? 'Entrar com meu convite' : 'Criar conta grátis',
  );
  protected readonly ctaQuery = computed(() => (this.inviteOnly() ? { convite: 1 } : { criar: 1 }));

  /**
   * Os três planos, do recomendado para o grátis. Tocar num leva o plano
   * escolhido para o cadastro, e de lá direto para o pagamento dele.
   */
  protected readonly tiers: readonly Tier[] = [
    {
      id: 'ia',
      name: 'Com IA',
      price: 'R$ 39,90',
      summary: '1.000 créditos de IA por mês e chat para tirar dúvidas',
      note: 'por mês',
      query: { criar: 1, plano: 'ia' },
      featured: true,
    },
    {
      id: 'essencial',
      name: 'Essencial',
      price: 'R$ 19,90',
      summary: 'Baralhos sem limite, 100 créditos de IA, PDF e foto',
      note: 'por mês',
      query: { criar: 1, plano: 'essencial' },
      featured: false,
    },
    {
      id: 'gratis',
      name: 'Grátis',
      price: 'R$ 0',
      summary: '3 baralhos e 20 créditos de IA por mês',
      note: 'sem cartão',
      query: { criar: 1 },
      featured: false,
    },
  ];

  constructor() {
    this.session
      .options()
      .then((o) => this.inviteOnly.set(o.invite_required))
      .catch(() => undefined);
    void this.credits.promo().then((p) => this.promo.set(p));
  }

  /** O preço do plano com o cupom da promoção, se ela cobre esse plano. */
  protected promoPrice(tier: string): string | null {
    const plan = this.promo()?.plans.find((p) => p.tier === tier);
    return plan ? brl(plan.price_cents) : null;
  }

  /** "07/12". */
  protected promoUntil(): string {
    const p = this.promo();
    return p
      ? new Date(p.redeem_until).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })
      : '';
  }
}
