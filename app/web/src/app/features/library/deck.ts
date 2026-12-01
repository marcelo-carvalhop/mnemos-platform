import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { BACK_MAX_GRAPHEMES, FRONT_MAX_GRAPHEMES } from '../../core/contract.g';
import { Store } from '../../core/store';
import { Sync } from '../../core/sync';

/**
 * Um baralho e seus cards.
 *
 * No computador a lista fica à esquerda e o editor à direita — salvar não fecha
 * nada, e o campo volta vazio pronto para o próximo: dez cards viram dez
 * minutos em vez de dez navegações.
 *
 * No celular o editor é uma folha que sobe por cima da lista ao tocar num card
 * ou em "Escrever card". Antes ele ficava embaixo da lista inteira e tocar num
 * card parecia não fazer nada: a edição abria ~2.000 px abaixo, fora da tela.
 *
 * Apagar o baralho mora no menu ⋯: é a ação mais rara e a mais destrutiva, e
 * não deve ser o botão mais visível da tela.
 *
 * Os limites de tamanho vêm do contrato (§7.6) porque o terminal de tinta
 * eletrônica tem uma tela finita: um card que não cabe nele não é um card.
 */
@Component({
  selector: 'app-deck',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, RouterLink],
  styleUrl: './deck.css',
  host: { '(document:keydown.escape)': 'dismiss()' },
  template: `
    @if (deck(); as current) {
      <header class="head">
        <div class="topline">
          <a class="back" routerLink="/biblioteca">
            <svg
              aria-hidden="true"
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <path d="m15 6-6 6 6 6" />
            </svg>
            Biblioteca
          </a>
          <div class="menu-wrap">
            <button
              type="button"
              class="more"
              aria-label="Opções do baralho"
              aria-haspopup="menu"
              [attr.aria-expanded]="menuOpen()"
              (click)="menuOpen.set(!menuOpen())"
            >
              <svg
                aria-hidden="true"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="currentColor"
              >
                <circle cx="6" cy="12" r="1.7" />
                <circle cx="12" cy="12" r="1.7" />
                <circle cx="18" cy="12" r="1.7" />
              </svg>
            </button>
            @if (menuOpen()) {
              <div class="menu" role="menu">
                <button type="button" role="menuitem" (click)="startRename()">
                  Renomear baralho
                </button>
                <button type="button" role="menuitem" class="destructive" (click)="removeDeck()">
                  Apagar baralho…
                </button>
              </div>
            }
          </div>
        </div>

        @if (renaming()) {
          <form class="rename" (submit)="saveName($event)">
            <label class="mn-sr-only" for="deck-name">Nome do baralho</label>
            <input id="deck-name" #nameField name="name" [(ngModel)]="nameDraft" maxlength="120" />
            <button type="submit" class="primary" [disabled]="!nameDraft().trim()">Salvar</button>
            <button type="button" class="ghost" (click)="renaming.set(false)">Cancelar</button>
          </form>
        } @else {
          <h1>{{ current.name }}</h1>
        }
        <p class="meta">
          {{ cards().length }} {{ cards().length === 1 ? 'card' : 'cards' }}
          @if (dueIds().size > 0) {
            · {{ dueIds().size }} vencendo
          }
          · {{ mature() }} {{ mature() === 1 ? 'maduro' : 'maduros' }}
        </p>

        <div class="actions">
          @if (dueIds().size > 0) {
            <a class="primary" routerLink="/estudar" [queryParams]="{ baralho: current.id }"
              >Estudar {{ dueIds().size }}</a
            >
          }
          <button type="button" class="ghost" (click)="compose()">Escrever card</button>
        </div>
      </header>

      <div class="split">
        <section class="list" aria-label="Cards do baralho">
          @if (cards().length === 0) {
            <div class="empty-box">
              <p>Nenhum card ainda.</p>
              <button type="button" class="link" (click)="compose()">Escrever o primeiro</button>
            </div>
          } @else {
            <p class="eyebrow">Cards · toque para editar</p>
            <ul>
              @for (card of cards(); track card.id) {
                <li [class.on]="editingId() === card.id">
                  <button type="button" (click)="edit(card.id)">
                    <span class="text">
                      <strong>{{ card.front }}</strong>
                      <span>{{ card.back }}</span>
                    </span>
                    @if (dueIds().has(card.id)) {
                      <span class="tag">hoje</span>
                    }
                  </button>
                </li>
              }
            </ul>
          }
        </section>

        <div
          class="backdrop"
          [class.open]="sheetOpen()"
          (click)="closeSheet()"
          aria-hidden="true"
        ></div>
        <section
          class="editor"
          [class.open]="sheetOpen()"
          [attr.aria-label]="editingId() ? 'Editar card' : 'Escrever card'"
        >
          <span class="grip" aria-hidden="true"></span>
          <div class="editor-head">
            <h2>{{ editingId() ? 'Editar card' : 'Escrever card' }}</h2>
            <button type="button" class="close" aria-label="Fechar" (click)="closeSheet()">
              <svg
                aria-hidden="true"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2"
              >
                <path d="M6 6l12 12M18 6 6 18" />
              </svg>
            </button>
          </div>

          <label>
            <span>Frente</span>
            <textarea #frontField [(ngModel)]="front" rows="2" [maxLength]="frontMax"></textarea>
            <small [class.over]="front().length > frontMax">
              {{ front().length }}/{{ frontMax }}
            </small>
          </label>

          <label>
            <span>Verso</span>
            <textarea [(ngModel)]="back" rows="4" [maxLength]="backMax"></textarea>
            <small [class.over]="back().length > backMax">{{ back().length }}/{{ backMax }}</small>
          </label>

          <!-- §7.6 — a prévia usa serifada porque imita o terminal de tinta
               eletrônica. Ver onde o texto quebra antes de salvar é o que
               impede um card que não cabe no aparelho. -->
          <div class="preview" aria-label="Como fica no aparelho">
            <p class="pf">{{ front() || 'A pergunta aparece aqui' }}</p>
            <hr />
            <p class="pb">{{ back() || 'E a resposta aqui' }}</p>
          </div>

          @if (notice(); as message) {
            <p class="notice" role="status">{{ message }}</p>
          }

          <div class="editor-actions">
            <button class="primary" type="button" [disabled]="!writable()" (click)="save()">
              {{ editingId() ? 'Salvar' : 'Adicionar card' }}
            </button>
            @if (editingId()) {
              <button type="button" class="ghost new" (click)="compose()">Novo</button>
              <button class="danger" type="button" (click)="removeCard()">Apagar card</button>
            }
          </div>
        </section>
      </div>
    } @else {
      <div class="gone">
        <p>Este baralho não existe mais.</p>
        <a routerLink="/biblioteca">Voltar para a Biblioteca</a>
      </div>
    }
  `,
})
export class Deck {
  private readonly store = inject(Store);
  private readonly sync = inject(Sync);
  private readonly router = inject(Router);

  readonly deckId = input.required<string>();
  /** `?card=…`: vindo da busca da Biblioteca, abre esse card no editor. */
  readonly card = input<string | undefined>();

  protected readonly frontMax = FRONT_MAX_GRAPHEMES;
  protected readonly backMax = BACK_MAX_GRAPHEMES;

  protected readonly front = signal('');
  protected readonly back = signal('');
  protected readonly editingId = signal<string | null>(null);
  /** No celular, a folha do editor aberta. No computador o editor está sempre à vista. */
  protected readonly sheetOpen = signal(false);
  protected readonly menuOpen = signal(false);
  protected readonly renaming = signal(false);
  protected readonly nameDraft = signal('');
  protected readonly notice = signal<string | null>(null);

  private readonly frontField = viewChild<ElementRef<HTMLTextAreaElement>>('frontField');
  private readonly nameField = viewChild<ElementRef<HTMLInputElement>>('nameField');

  protected readonly deck = computed(() =>
    this.store.liveDecks().find((d) => d.id === this.deckId()),
  );
  protected readonly cards = computed(() => this.store.cardsOfDeck(this.deckId()));
  protected readonly mature = computed(() => this.store.matureCount(this.deckId()));
  /** Os cards deste baralho que estão na fila de hoje. */
  protected readonly dueIds = computed(
    () =>
      new Set(
        this.store
          .due()
          .filter((c) => c.deck_id === this.deckId())
          .map((c) => c.id),
      ),
  );

  protected readonly writable = computed(
    () => this.front().trim().length > 0 && this.back().trim().length > 0,
  );

  constructor() {
    // Vindo da busca: abre o card pedido assim que os cards estiverem na memória.
    // Uma vez por card pedido: salvar muda a lista de cards e não deve reabrir.
    effect(() => {
      const wanted = this.card();
      const present = this.cards().some((c) => c.id === wanted);
      if (wanted && present && wanted !== this.opened) {
        this.opened = wanted;
        untracked(() => this.edit(wanted));
      }
    });
  }

  private opened: string | undefined;

  protected edit(id: string): void {
    const card = this.cards().find((c) => c.id === id);
    if (!card) return;
    this.editingId.set(id);
    this.front.set(card.front);
    this.back.set(card.back);
    this.notice.set(null);
    this.open();
  }

  /** "Escrever card": o editor vazio, pronto para o próximo. */
  protected compose(): void {
    this.editingId.set(null);
    this.front.set('');
    this.back.set('');
    this.notice.set(null);
    this.open();
  }

  private open(): void {
    this.menuOpen.set(false);
    this.sheetOpen.set(true);
    setTimeout(() => this.frontField()?.nativeElement.focus({ preventScroll: true }));
  }

  protected closeSheet(): void {
    this.sheetOpen.set(false);
    this.editingId.set(null);
    this.front.set('');
    this.back.set('');
    this.notice.set(null);
  }

  /** Esc fecha o que estiver aberto: o menu, o nome em edição ou a folha. */
  protected dismiss(): void {
    if (this.menuOpen()) this.menuOpen.set(false);
    else if (this.renaming()) this.renaming.set(false);
    else if (this.sheetOpen()) this.closeSheet();
  }

  protected save(): void {
    if (!this.writable()) return;
    const front = this.front().trim();
    const back = this.back().trim();
    const editing = this.editingId();

    if (editing) {
      this.store.updateCard(editing, { front, back });
      this.closeSheet();
    } else {
      this.store.createCard(this.deckId(), front, back);
      // Escrever em série: o campo volta vazio e o editor continua aberto.
      this.front.set('');
      this.back.set('');
      this.notice.set('Card adicionado. Escreva o próximo ou feche.');
      setTimeout(() => this.frontField()?.nativeElement.focus({ preventScroll: true }));
    }
    void this.sync.syncNow();
  }

  protected removeCard(): void {
    const editing = this.editingId();
    if (!editing) return;
    if (!confirm('Apagar este card? O histórico de revisões é preservado.')) return;
    this.store.deleteCard(editing);
    this.closeSheet();
    void this.sync.syncNow();
  }

  protected startRename(): void {
    this.menuOpen.set(false);
    this.nameDraft.set(this.deck()?.name ?? '');
    this.renaming.set(true);
    setTimeout(() => this.nameField()?.nativeElement.select());
  }

  protected saveName(event: Event): void {
    event.preventDefault();
    const name = this.nameDraft().trim();
    if (!name) return;
    this.store.renameDeck(this.deckId(), name);
    this.renaming.set(false);
    void this.sync.syncNow();
  }

  protected async removeDeck(): Promise<void> {
    this.menuOpen.set(false);
    // §3 — apagar escreve uma lápide, e a confirmação existe porque isso leva
    // os cards junto.
    const name = this.deck()?.name ?? '';
    if (!confirm(`Apagar "${name}" e todos os seus cards? O histórico de revisões é preservado.`)) {
      return;
    }
    this.store.deleteDeck(this.deckId());
    await this.sync.syncNow();
    await this.router.navigate(['/biblioteca']);
  }
}
