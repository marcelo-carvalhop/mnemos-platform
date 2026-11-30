import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Credits, brl, type CouponOffer } from '../../core/credits';
import { Session } from '../../core/session';

interface SampleCard {
  deck: string;
  front: string;
  back: string;
}

type Surface = 'phone' | 'web' | 'ink';

/**
 * A landing — uma tela que o aplicativo não tem.
 *
 * Quem chega aqui não sabe o que é repetição espaçada e não deveria precisar
 * saber para entender a promessa. Por isso o texto fala do resultado — o que
 * você aprendeu volta na hora certa — e não do algoritmo.
 *
 * O card do herói funciona de verdade (virar e responder), porque mostrar o
 * gesto ensina mais que qualquer frase sobre ele. Os textos dos botões seguem
 * o servidor: num servidor só para convidados eles falam de convite.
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

  protected readonly cards: readonly SampleCard[] = [
    {
      deck: 'Direito Constitucional',
      front: 'Qual é o quórum para aprovar uma emenda à Constituição?',
      back: 'Três quintos dos votos, em dois turnos, em cada Casa do Congresso (art. 60, § 2º).',
    },
    {
      deck: 'Geografia',
      front: 'Por que existem as estações do ano?',
      back: 'Pela inclinação do eixo da Terra, que muda o ângulo com que o Sol chega a cada hemisfério.',
    },
    {
      deck: 'Bioquímica',
      front: 'Qual organela produz a maior parte do ATP da célula?',
      back: 'A mitocôndria, pela fosforilação oxidativa na membrana interna.',
    },
  ];

  protected readonly grades = [
    { label: 'Errei', interval: '10 min', tone: 'again' },
    { label: 'Difícil', interval: '2 d', tone: 'hard' },
    { label: 'Bom', interval: '5 d', tone: 'good' },
    { label: 'Fácil', interval: '12 d', tone: 'easy' },
  ] as const;

  private readonly index = signal(0);
  protected readonly shown = signal(false);
  protected readonly card = computed(() => this.cards[this.index() % this.cards.length]);
  protected readonly position = computed(() => (this.index() % this.cards.length) + 1);

  protected readonly surface = signal<Surface>('phone');

  /** Na dúvida, fala de convite: é o modo do beta. */
  protected readonly inviteOnly = signal(true);

  protected readonly ctaShort = computed(() =>
    this.inviteOnly() ? 'Tenho um convite' : 'Criar conta',
  );
  protected readonly ctaLong = computed(() =>
    this.inviteOnly() ? 'Entrar com meu convite' : 'Criar conta grátis',
  );
  /** Quem chega pelo convite cai direto em criar conta, com o ingresso do beta. */
  protected readonly ctaQuery = computed(() => (this.inviteOnly() ? { convite: 1 } : { criar: 1 }));

  /**
   * Os três planos. O botão leva o plano escolhido para o cadastro, e de lá
   * direto para o pagamento dele: a escolha não se perde no caminho.
   */
  protected readonly tiers = [
    {
      id: 'gratis',
      name: 'Grátis',
      tagline: 'Para conhecer o Mnemos.',
      price: 'R$ 0',
      per: '',
      note: 'Sem cartão, sem prazo.',
      cta: 'Começar grátis',
      query: { criar: 1 },
      featured: false,
      items: [
        'Até 3 baralhos',
        '20 créditos de IA por mês, para gerar de um assunto',
        'Revisão com cronograma no celular e no navegador',
        'Terminal e-ink, se você tiver um',
      ],
    },
    {
      id: 'essencial',
      name: 'Essencial',
      tagline: 'Para estudar tudo o que você precisa.',
      price: 'R$ 19,90',
      per: '/mês',
      note: 'Cartão ou Pix.',
      cta: 'Assinar o Essencial',
      query: { criar: 1, plano: 'essencial' },
      featured: false,
      items: [
        'Tudo do Grátis',
        'Baralhos sem limite',
        '100 créditos de IA por mês',
        'Cards gerados de assunto, texto, foto ou PDF',
      ],
    },
    {
      id: 'ia',
      name: 'Com IA',
      tagline: 'Para quem cria cards com IA toda semana.',
      price: 'R$ 39,90',
      per: '/mês',
      note: 'Cartão ou Pix.',
      cta: 'Assinar o Com IA',
      query: { criar: 1, plano: 'ia' },
      featured: true,
      items: [
        'Tudo do Essencial',
        '1.000 créditos de IA por mês',
        'Uma IA para tirar dúvidas enquanto você estuda',
        'Geração que falha não gasta crédito',
      ],
    },
  ];

  /** "Avise-me" do terminal esgotado. */
  protected readonly terminalEmail = signal('');
  protected readonly terminalBusy = signal(false);
  protected readonly terminalSent = signal<string | null>(null);
  protected readonly terminalProblem = signal<string | null>(null);

  protected async notifyTerminal(event: Event): Promise<void> {
    event.preventDefault();
    const email = this.terminalEmail().trim();
    if (!email.includes('@') || this.terminalBusy()) {
      this.terminalProblem.set('Confira o e-mail.');
      return;
    }
    this.terminalBusy.set(true);
    this.terminalProblem.set(null);
    try {
      await this.session.joinWaitlist(email, 'terminal');
      this.terminalSent.set(email);
    } catch {
      this.terminalProblem.set('Não consegui registrar agora. Tente de novo em instantes.');
    } finally {
      this.terminalBusy.set(false);
    }
  }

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

  protected reveal(): void {
    this.shown.set(true);
  }

  protected grade(): void {
    this.index.update((i) => i + 1);
    this.shown.set(false);
  }
}
