import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import {
  AdminApi,
  adminProblem,
  ago,
  when,
  type InvitePerson,
  type InviteSummary,
} from './admin-api';

@Component({
  selector: 'app-admin-invites',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, RouterLink],
  styleUrl: './admin.css',
  template: `
    <header class="head">
      <div>
        <span class="eyebrow">{{ activeCount() }} ativos</span>
        <h1>Convites</h1>
      </div>
      @if (!creating()) {
        <button type="button" class="btn primary" (click)="openCreate()">Criar convite</button>
      }
    </header>

    <div class="stack">
      @if (created(); as c) {
        <div class="banner ok" role="status">
          <strong>Convite "{{ c.label }}" criado.</strong> O código é
          <strong class="code-show">{{ c.code }}</strong
          >. Copie agora: por segurança ele não aparece de novo (o servidor guarda só uma impressão
          dele, como faz com senhas).
          <div class="actions" style="margin-top: 10px">
            <button type="button" class="btn" (click)="copy(c.code)">
              {{ copied() ? 'Copiado' : 'Copiar o código' }}
            </button>
            <button type="button" class="btn" (click)="created.set(null)">Pronto</button>
          </div>
        </div>
      }

      @if (creating()) {
        <form class="panel" (submit)="create($event)">
          <h2>Novo convite</h2>
          <div class="fields">
            <label class="field"
              >Nome (só você vê)
              <input name="label" [(ngModel)]="label" placeholder="Ex.: Turma de farmácia"
            /></label>
            <label class="field"
              >Limite de contas (opcional)
              <input name="limit" inputmode="numeric" [(ngModel)]="limit" placeholder="Sem limite"
            /></label>
            <label class="field"
              >Código do autenticador
              <input
                class="code"
                name="code"
                inputmode="numeric"
                maxlength="6"
                placeholder="000000"
                [(ngModel)]="code"
            /></label>
          </div>
          <p class="note">Quem entrar com este convite ganha o plano com IA do beta.</p>
          @if (problem(); as p) {
            <p class="problem" role="alert">{{ p }}</p>
          }
          <div class="actions" style="justify-content: flex-end">
            <button type="button" class="btn" (click)="creating.set(false)">Cancelar</button>
            <button
              type="submit"
              class="btn primary"
              [disabled]="busy() || label.trim().length < 2 || !validCode()"
            >
              Criar
            </button>
          </div>
        </form>
      }

      <section class="layout">
        <div class="stack grow">
          @for (i of invites(); track i.id) {
            <article
              class="panel"
              [style.border-color]="selected()?.id === i.id ? 'var(--mn-highlight)' : null"
            >
              <div class="panel-head" style="align-items: flex-start">
                <div class="stack" style="gap: 6px">
                  <div class="pills" style="align-items: center">
                    <h2 style="font-size: 18px">{{ i.label }}</h2>
                    @if (i.id) {
                      <span class="tag" [class.ok]="!i.revoked" [class.muted]="i.revoked">{{
                        i.revoked ? 'REVOGADO' : 'ATIVO'
                      }}</span>
                    }
                  </div>
                  @if (i.id) {
                    <span class="note"
                      >código {{ i.hint }}-…· criado {{ when(i.created_at) }} ·
                      {{ i.max_uses ? 'até ' + i.max_uses + ' contas' : 'sem limite' }}</span
                    >
                  } @else {
                    <span class="note">contas de antes dos convites, ou criadas sem código</span>
                  }
                </div>
              </div>
              <dl class="facts" style="grid-template-columns: repeat(auto-fit, minmax(120px, 1fr))">
                <div>
                  <dt>Contas</dt>
                  <dd class="big">{{ i.people }}</dd>
                </div>
                <div>
                  <dt>Estudaram em 7 dias</dt>
                  <dd class="big">{{ i.active }}</dd>
                </div>
                <div>
                  <dt>Viraram pagantes</dt>
                  <dd class="big">{{ i.paying }}</dd>
                </div>
                <div>
                  <dt>Créditos no mês</dt>
                  <dd class="big">{{ i.credits }}</dd>
                </div>
              </dl>
              <div class="actions">
                <button type="button" class="btn" (click)="showPeople(i)">Ver as pessoas</button>
                @if (i.id && !i.revoked && revoking() !== i.id) {
                  <button type="button" class="btn danger-ghost" (click)="askRevoke(i.id)">
                    Revogar
                  </button>
                }
              </div>
              @if (revoking() === i.id) {
                <form class="confirm warn" (submit)="revoke($event, i.id)">
                  <p class="lede">
                    O código para de funcionar agora. Quem já entrou com ele continua com a conta e
                    o plano.
                  </p>
                  <div class="actions" style="align-items: flex-end">
                    <label class="field"
                      >Código do autenticador
                      <input
                        class="code"
                        name="rcode"
                        inputmode="numeric"
                        maxlength="6"
                        placeholder="000000"
                        [(ngModel)]="code"
                    /></label>
                    <button type="button" class="btn" (click)="revoking.set(null)">Cancelar</button>
                    <button type="submit" class="btn danger" [disabled]="busy() || !validCode()">
                      Revogar convite
                    </button>
                  </div>
                  @if (problem(); as p) {
                    <p class="problem" role="alert">{{ p }}</p>
                  }
                </form>
              }
            </article>
          } @empty {
            <p class="loading">Carregando…</p>
          }
        </div>

        <aside class="panel side" aria-label="Pessoas do convite">
          <span class="eyebrow">Quem entrou com</span>
          <h2>{{ selected()?.label ?? 'Escolha um convite' }}</h2>
          @for (p of people(); track p.id) {
            <a class="person" [routerLink]="['/admin/contas', p.id]">
              <span class="who"
                ><span>{{ p.email }}</span
                ><small>entrou {{ when(p.joined) }}</small></span
              >
              <span class="muted">{{ ago(p.last_active) }}{{ p.test ? ' · teste' : '' }}</span>
            </a>
          } @empty {
            @if (selected()) {
              <p class="note">Ninguém entrou com este convite ainda.</p>
            }
          }
        </aside>
      </section>
    </div>
  `,
  styles: `
    .layout {
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      align-items: flex-start;
    }
    .grow {
      flex: 999 1 560px;
      min-width: 0;
    }
    .side {
      flex: 1 1 320px;
      gap: 6px;
    }
    .big {
      font-size: 22px;
      font-weight: 600;
    }
    .person {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      min-height: 52px;
      border-top: 1px solid var(--mn-line);
      color: var(--mn-text);
      text-decoration: none;
      font-size: 14px;
    }
    .code-show {
      font-family: var(--mn-font-mono, 'Geist Mono', monospace);
      letter-spacing: 0.08em;
    }
  `,
})
export class AdminInvites {
  private readonly api = inject(AdminApi);
  protected readonly invites = signal<InviteSummary[]>([]);
  protected readonly selected = signal<InviteSummary | null>(null);
  protected readonly people = signal<InvitePerson[]>([]);
  protected readonly creating = signal(false);
  protected readonly revoking = signal<string | null>(null);
  protected readonly created = signal<{ label: string; code: string } | null>(null);
  protected readonly copied = signal(false);
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);
  protected readonly when = when;
  protected readonly ago = ago;
  protected label = '';
  protected limit = '';
  protected code = '';

  constructor() {
    void this.load();
  }

  protected activeCount(): number {
    return this.invites().filter((i) => i.id && !i.revoked).length;
  }

  protected validCode(): boolean {
    return /^\d{6}$/.test(this.code);
  }

  private async load(): Promise<void> {
    const { invites } = await this.api.invites();
    this.invites.set(invites);
    if (!this.selected() && invites.length) void this.showPeople(invites[0]);
  }

  protected async showPeople(invite: InviteSummary): Promise<void> {
    this.selected.set(invite);
    this.people.set([]);
    this.people.set((await this.api.invitePeople(invite.id)).people);
  }

  protected openCreate(): void {
    this.label = '';
    this.limit = '';
    this.code = '';
    this.problem.set(null);
    this.creating.set(true);
  }

  protected askRevoke(id: string): void {
    this.code = '';
    this.problem.set(null);
    this.revoking.set(id);
  }

  protected async create(event: Event): Promise<void> {
    event.preventDefault();
    if (this.busy() || this.label.trim().length < 2 || !this.validCode()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      const limit = Number(this.limit);
      const result = await this.api.createInvite({
        label: this.label.trim(),
        max_uses: Number.isInteger(limit) && limit > 0 ? limit : null,
        code: this.code,
      });
      this.created.set({ label: result.invite.label, code: result.invite_code });
      this.copied.set(false);
      this.creating.set(false);
      await this.load();
    } catch (e) {
      this.problem.set(adminProblem(e));
    } finally {
      this.busy.set(false);
    }
  }

  protected async revoke(event: Event, id: string): Promise<void> {
    event.preventDefault();
    if (this.busy() || !this.validCode()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      this.invites.set((await this.api.revokeInvite(id, this.code)).invites);
      this.revoking.set(null);
    } catch (e) {
      this.problem.set(adminProblem(e));
    } finally {
      this.busy.set(false);
    }
  }

  protected async copy(text: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(text);
      this.copied.set(true);
    } catch {
      this.copied.set(false);
    }
  }
}
