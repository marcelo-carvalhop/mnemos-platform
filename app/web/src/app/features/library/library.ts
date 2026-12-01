import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Store } from '../../core/store';

type Filter = 'all' | 'due' | 'mature';

/**
 * A biblioteca (§5.12).
 *
 * Existe para criar, abrir e organizar conteúdo. Métricas de retenção e
 * sequência pertencem a Progresso — a proporção de maduros aparece aqui como
 * barra porque é a única coisa que diz se um baralho está sendo estudado ou
 * apenas guardado.
 *
 * O cartão inteiro abre o baralho; o único botão dentro dele é "Estudar N",
 * quando há o que estudar. Antes eram dois botões ("Estudar" e "Abrir") e o
 * resto do cartão não respondia ao toque.
 *
 * A busca é local e imediata: os cards já estão em memória, então filtrar não
 * precisa de rede. Cada resultado diz de que baralho é e abre o card direto no
 * editor.
 */
@Component({
  selector: 'app-library',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, FormsModule],
  styleUrl: './library.css',
  template: `
    <header class="head">
      <h1>Biblioteca</h1>
      <a class="create" routerLink="/criar">Criar com IA</a>
    </header>

    <div class="tools">
      <input
        class="search"
        type="search"
        [(ngModel)]="query"
        placeholder="Buscar em baralhos e cards"
        aria-label="Buscar em baralhos e cards"
      />
      @if (!searching() && decks().length > 0) {
        <div class="chips" role="group" aria-label="Filtro">
          @for (option of filters(); track option.id) {
            <button
              type="button"
              [class.on]="filter() === option.id"
              [attr.aria-pressed]="filter() === option.id"
              (click)="filter.set(option.id)"
            >
              {{ option.label }} <span class="count">{{ option.count }}</span>
            </button>
          }
        </div>
      }
    </div>

    @if (searching()) {
      <section aria-label="Resultados da busca">
        <p class="found" role="status">
          @if (matches().length === 0) {
            Nada encontrado para “{{ query().trim() }}”.
          } @else {
            {{ matches().length }} {{ matches().length === 1 ? 'card' : 'cards' }} com “{{
              query().trim()
            }}”
          }
        </p>
        @if (matches().length > 0) {
          <ul class="results">
            @for (hit of matches(); track hit.card.id) {
              <li>
                <a
                  [routerLink]="['/biblioteca', hit.card.deck_id]"
                  [queryParams]="{ card: hit.card.id }"
                >
                  <span class="from">{{ hit.deck }}</span>
                  <strong>{{ hit.card.front }}</strong>
                  <span class="back">{{ hit.card.back }}</span>
                </a>
              </li>
            }
          </ul>
        }
      </section>
    } @else if (decks().length === 0) {
      <section class="empty">
        <h2>Comece por um assunto</h2>
        <p>
          Diga o que você quer aprender e a IA escreve os cards. Você aprova um por um antes de
          qualquer coisa virar baralho.
        </p>
        <a class="create" routerLink="/criar">Criar com IA</a>
      </section>
    } @else if (visible().length === 0) {
      <section class="empty small">
        @if (filter() === 'mature') {
          <h2>Nenhum baralho maduro ainda</h2>
          <p>
            Um card amadurece quando a próxima revisão dele fica a 3 semanas ou mais. Continue
            revisando e eles aparecem aqui.
          </p>
        } @else {
          <h2>Nada vencendo agora</h2>
          <p>Todos os baralhos estão em dia. Volte quando Hoje mostrar cards para revisar.</p>
        }
        <button type="button" class="link" (click)="filter.set('all')">
          Ver todos os baralhos
        </button>
      </section>
    } @else {
      <ul class="decks">
        @for (deck of visible(); track deck.id) {
          <li>
            <!-- O link cobre o cartão inteiro; o botão de estudar fica por cima. -->
            <a class="cover" [routerLink]="['/biblioteca', deck.id]">
              <h2>{{ deck.name }}</h2>
            </a>
            <p class="updated">
              {{ countOf(deck.id) }} {{ countOf(deck.id) === 1 ? 'card' : 'cards' }} · atualizado
              {{ updatedOf(deck.updated_at) }}
            </p>
            @if (countOf(deck.id) > 0) {
              <!-- Três segmentos em vez de três números: a proporção entre o
                   que vence, o que já está firme e o resto se lê antes de
                   qualquer legenda. -->
              <div class="bar" aria-hidden="true">
                @if (dueOf(deck.id) > 0) {
                  <span class="due" [style.flex]="dueOf(deck.id)"></span>
                }
                @if (matureOf(deck.id) > 0) {
                  <span class="mature" [style.flex]="matureOf(deck.id)"></span>
                }
                <span class="rest" [style.flex]="restOf(deck.id)"></span>
              </div>
            }
            <div class="foot">
              <!-- §5.2 — "maduros", nunca "concluído": nada é concluído em
                   repetição espaçada. -->
              <p class="meta">
                @if (dueOf(deck.id) > 0) {
                  <span class="due"
                    ><i class="dot" aria-hidden="true"></i>{{ dueOf(deck.id) }} vencendo</span
                  >
                }
                <span class="mature-label"
                  ><i class="dot" aria-hidden="true"></i>{{ matureOf(deck.id) }}
                  {{ matureOf(deck.id) === 1 ? 'maduro' : 'maduros' }}</span
                >
              </p>
              @if (dueOf(deck.id) > 0) {
                <a class="study" routerLink="/estudar" [queryParams]="{ baralho: deck.id }"
                  >Estudar {{ dueOf(deck.id) }}</a
                >
              }
            </div>
          </li>
        }
      </ul>
    }
  `,
})
export class Library {
  private readonly store = inject(Store);

  protected readonly query = signal('');
  protected readonly filter = signal<Filter>('all');
  protected readonly decks = computed(() => this.store.liveDecks());
  protected readonly searching = computed(() => this.query().trim().length > 1);

  /** Quantos cards de cada baralho estão na fila de hoje. */
  private readonly dueByDeck = computed(() => {
    const counts = new Map<string, number>();
    for (const card of this.store.due()) {
      counts.set(card.deck_id, (counts.get(card.deck_id) ?? 0) + 1);
    }
    return counts;
  });

  private readonly byFilter = computed(() => {
    const decks = this.decks();
    return {
      all: decks,
      due: decks.filter((d) => this.dueOf(d.id) > 0),
      mature: decks.filter((d) => this.matureOf(d.id) > 0),
    };
  });

  /** Os filtros com quantos baralhos cada um mostra: um filtro vazio não surpreende. */
  protected readonly filters = computed(() => {
    const groups = this.byFilter();
    return [
      { id: 'all' as const, label: 'Todos', count: groups.all.length },
      { id: 'due' as const, label: 'Vencendo', count: groups.due.length },
      { id: 'mature' as const, label: 'Maduros', count: groups.mature.length },
    ];
  });

  protected readonly visible = computed(() => this.byFilter()[this.filter()]);

  protected readonly matches = computed(() => {
    const needle = this.query().trim().toLocaleLowerCase('pt-BR');
    if (needle.length < 2) return [];
    const names = new Map(this.decks().map((d) => [d.id, d.name]));
    return this.store
      .liveCards()
      .filter(
        (c) =>
          c.front.toLocaleLowerCase('pt-BR').includes(needle) ||
          c.back.toLocaleLowerCase('pt-BR').includes(needle),
      )
      .slice(0, 40)
      .map((card) => ({ card, deck: names.get(card.deck_id) ?? '' }));
  });

  protected countOf(deckId: string): number {
    return this.store.cardsOfDeck(deckId).length;
  }

  protected matureOf(deckId: string): number {
    return this.store.matureCount(deckId);
  }

  /** "ontem", "há 4 dias" — quando o baralho mudou pela última vez. */
  protected updatedOf(iso: string): string {
    const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
    if (days <= 0) return 'hoje';
    if (days === 1) return 'ontem';
    if (days < 30) return `há ${days} dias`;
    return 'em ' + new Date(iso).toLocaleDateString('pt-BR', { day: 'numeric', month: 'long' });
  }

  protected dueOf(deckId: string): number {
    return this.dueByDeck().get(deckId) ?? 0;
  }

  /** O que não vence hoje nem está maduro — o meio da tabela. */
  protected restOf(deckId: string): number {
    return Math.max(0, this.countOf(deckId) - this.dueOf(deckId) - this.matureOf(deckId));
  }
}
