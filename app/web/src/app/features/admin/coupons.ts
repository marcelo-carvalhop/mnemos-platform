import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AdminApi, adminProblem, brl, when, type CouponSummary } from './admin-api';

/** "9,90" ou "9.90" → 990; vazio → null. */
function cents(text: string): number | null {
  const clean = text.replace(/[^\d,.]/g, '').replace(',', '.');
  if (!clean) return null;
  const value = Math.round(Number(clean) * 100);
  return Number.isFinite(value) && value > 0 ? value : null;
}

/**
 * Cupons: o preço promocional de cada plano por alguns meses. Quem paga com o
 * cupom fica com esse preço até o fim dos meses, no cartão e no Pix. Um cupom
 * em destaque aparece no site e já vem aplicado na tela de compra.
 */
@Component({
  selector: 'app-admin-coupons',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule],
  styleUrl: './admin.css',
  template: `
    <header class="head">
      <div>
        <span class="eyebrow">{{ activeCount() }} valendo</span>
        <h1>Cupons</h1>
      </div>
      @if (!creating()) {
        <button type="button" class="btn primary" (click)="openCreate()">Criar cupom</button>
      }
    </header>

    <div class="stack">
      @if (creating()) {
        <form class="panel" (submit)="create($event)">
          <h2>Novo cupom</h2>
          <div class="fields">
            <label class="field"
              >Código (o que a pessoa digita)
              <input
                name="coupon"
                class="code"
                autocapitalize="characters"
                [(ngModel)]="coupon"
                placeholder="Ex.: CYBER26"
            /></label>
            <label class="field"
              >Nome da promoção (aparece no site)
              <input name="description" [(ngModel)]="description" placeholder="Ex.: Cyber Monday"
            /></label>
            <label class="field"
              >Essencial com o cupom (R$)
              <input name="ess" inputmode="decimal" [(ngModel)]="essencial" placeholder="9,90"
            /></label>
            <label class="field"
              >Com IA com o cupom (R$)
              <input name="ia" inputmode="decimal" [(ngModel)]="ia" placeholder="29,90"
            /></label>
            <label class="field"
              >Pode ser usado até (inclusive) <input name="until" type="date" [(ngModel)]="until"
            /></label>
            <label class="field"
              >Meses com o preço do cupom
              <input name="months" inputmode="numeric" [(ngModel)]="months" placeholder="6"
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
          <label class="check">
            <input type="checkbox" name="featured" [(ngModel)]="featured" />
            Mostrar no site e já aplicar na tela de compra (tira o destaque de outro cupom)
          </label>
          <p class="note">
            Preço cheio hoje: Essencial {{ brl(list.essencial) }} e Com IA {{ brl(list.ia) }}. Deixe
            um plano em branco para o cupom não valer nele. Pacotes de créditos não têm cupom.
          </p>
          @if (problem(); as p) {
            <p class="problem" role="alert">{{ p }}</p>
          }
          <div class="actions" style="justify-content: flex-end">
            <button type="button" class="btn" (click)="creating.set(false)">Cancelar</button>
            <button type="submit" class="btn primary" [disabled]="busy() || !ready()">Criar</button>
          </div>
        </form>
      }

      @for (c of coupons(); track c.coupon) {
        <article class="panel">
          <div class="panel-head" style="align-items: flex-start">
            <div class="stack" style="gap: 6px">
              <div class="pills" style="align-items: center">
                <h2 class="code-show" style="font-size: 18px">{{ c.coupon }}</h2>
                <span class="tag" [class.ok]="live(c)" [class.muted]="!live(c)">{{
                  !c.active ? 'DESATIVADO' : c.expired ? 'EXPIROU' : 'VALENDO'
                }}</span>
                @if (c.featured && live(c)) {
                  <span class="tag">NO SITE</span>
                }
              </div>
              <span class="note"
                >{{ c.description || 'Sem nome' }} · pode ser usado até {{ when(c.redeem_until) }} ·
                {{
                  c.max_redemptions ? 'até ' + c.max_redemptions + ' contas' : 'sem limite'
                }}</span
              >
            </div>
          </div>
          <dl class="facts" style="grid-template-columns: repeat(auto-fit, minmax(140px, 1fr))">
            <div>
              <dt>Essencial</dt>
              <dd class="big">{{ c.essencial_cents ? brl(c.essencial_cents) : '—' }}</dd>
            </div>
            <div>
              <dt>Com IA</dt>
              <dd class="big">{{ c.ia_cents ? brl(c.ia_cents) : '—' }}</dd>
            </div>
            <div>
              <dt>Por quanto tempo</dt>
              <dd class="big">{{ c.months }} {{ c.months === 1 ? 'mês' : 'meses' }}</dd>
            </div>
            <div>
              <dt>Contas que usaram</dt>
              <dd class="big">{{ c.used }}</dd>
            </div>
          </dl>
          @if (editing() === c.coupon) {
            <form class="confirm" (submit)="apply($event, c)">
              <p class="lede">{{ pendingText() }}</p>
              <div class="actions" style="align-items: flex-end">
                <label class="field"
                  >Código do autenticador
                  <input
                    class="code"
                    name="ucode"
                    inputmode="numeric"
                    maxlength="6"
                    placeholder="000000"
                    [(ngModel)]="code"
                /></label>
                <button type="button" class="btn" (click)="editing.set(null)">Cancelar</button>
                <button type="submit" class="btn primary" [disabled]="busy() || !validCode()">
                  Confirmar
                </button>
              </div>
              @if (problem(); as p) {
                <p class="problem" role="alert">{{ p }}</p>
              }
            </form>
          } @else {
            <div class="actions">
              @if (c.active && !c.expired) {
                <button type="button" class="btn" (click)="ask(c, { featured: !c.featured })">
                  {{ c.featured ? 'Tirar do site' : 'Mostrar no site' }}
                </button>
              }
              <button
                type="button"
                class="btn"
                [class.danger-ghost]="c.active"
                (click)="ask(c, { active: !c.active })"
              >
                {{ c.active ? 'Desativar' : 'Ativar de novo' }}
              </button>
            </div>
          }
        </article>
      } @empty {
        <p class="note">Nenhum cupom ainda.</p>
      }
    </div>
  `,
  styles: `
    .big {
      font-size: 22px;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    .code-show {
      font-family: var(--mn-font-mono, 'Geist Mono', monospace);
      letter-spacing: 0.06em;
    }
    .check {
      display: flex;
      gap: 8px;
      align-items: center;
      font-size: 14px;
    }
  `,
})
export class AdminCoupons {
  private readonly api = inject(AdminApi);
  protected readonly coupons = signal<CouponSummary[]>([]);
  protected readonly creating = signal(false);
  protected readonly editing = signal<string | null>(null);
  protected readonly pending = signal<{ active?: boolean; featured?: boolean }>({});
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);
  protected readonly brl = brl;
  protected readonly when = when;
  protected list = { essencial: 1990, ia: 3990 };
  protected coupon = '';
  protected description = '';
  protected essencial = '';
  protected ia = '';
  protected until = '';
  protected months = '6';
  protected limit = '';
  protected featured = true;
  protected code = '';

  constructor() {
    void this.load();
  }

  private async load(): Promise<void> {
    this.show((await this.api.coupons()).coupons);
  }

  private show(list: CouponSummary[]): void {
    this.coupons.set(list);
    if (list.length)
      this.list = { essencial: list[0].essencial_list_cents, ia: list[0].ia_list_cents };
  }

  protected live(c: CouponSummary): boolean {
    return c.active && !c.expired;
  }

  protected activeCount(): number {
    return this.coupons().filter((c) => this.live(c)).length;
  }

  protected validCode(): boolean {
    return /^\d{6}$/.test(this.code);
  }

  protected ready(): boolean {
    const months = Number(this.months);
    return (
      /^[A-Za-z0-9][A-Za-z0-9_-]{2,39}$/.test(this.coupon.trim()) &&
      (cents(this.essencial) !== null || cents(this.ia) !== null) &&
      /^\d{4}-\d{2}-\d{2}$/.test(this.until) &&
      Number.isInteger(months) &&
      months >= 1 &&
      months <= 24 &&
      this.validCode()
    );
  }

  protected openCreate(): void {
    this.coupon = '';
    this.description = '';
    this.essencial = '';
    this.ia = '';
    this.until = '';
    this.months = '6';
    this.limit = '';
    this.featured = true;
    this.code = '';
    this.problem.set(null);
    this.creating.set(true);
  }

  protected async create(event: Event): Promise<void> {
    event.preventDefault();
    if (this.busy() || !this.ready()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      const limit = Number(this.limit);
      const result = await this.api.createCoupon({
        coupon: this.coupon.trim().toUpperCase(),
        description: this.description.trim(),
        essencial_cents: cents(this.essencial),
        ia_cents: cents(this.ia),
        redeem_until: this.until,
        months: Number(this.months),
        max_redemptions: Number.isInteger(limit) && limit > 0 ? limit : null,
        featured: this.featured,
        code: this.code,
      });
      this.show(result.coupons);
      this.creating.set(false);
    } catch (e) {
      this.problem.set(adminProblem(e));
    } finally {
      this.busy.set(false);
    }
  }

  protected ask(c: CouponSummary, change: { active?: boolean; featured?: boolean }): void {
    this.code = '';
    this.problem.set(null);
    this.pending.set(change);
    this.editing.set(c.coupon);
  }

  protected pendingText(): string {
    const change = this.pending();
    if (change.active === false)
      return 'O código para de funcionar agora. Quem já usou continua com o preço até o fim dos meses.';
    if (change.active === true) return 'O código volta a funcionar até a data de validade.';
    if (change.featured === true)
      return 'O cupom aparece no site e já vem aplicado na tela de compra.';
    return 'O cupom sai do site. O código continua funcionando para quem digitar.';
  }

  protected async apply(event: Event, c: CouponSummary): Promise<void> {
    event.preventDefault();
    if (this.busy() || !this.validCode()) return;
    this.busy.set(true);
    this.problem.set(null);
    try {
      this.show(
        (await this.api.updateCoupon(c.coupon, { ...this.pending(), code: this.code })).coupons,
      );
      this.editing.set(null);
    } catch (e) {
      this.problem.set(adminProblem(e));
    } finally {
      this.busy.set(false);
    }
  }
}
