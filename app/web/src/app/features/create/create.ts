import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { TOPIC_MAX_CHARS } from '../../core/contract.g';
import { ApiError } from '../../core/api';
import { failureForCode, failureForError } from '../../core/error-copy';
import { type Briefing, Generation } from '../../core/generation';
import { Credits, requiredToGenerate } from '../../core/credits';
import { Store } from '../../core/store';
import { Sync } from '../../core/sync';
import { BriefingTalk, type BriefingChoice } from './briefing';
import { Paywall, type PaywallReason } from '../paywall/paywall';

/** De onde os cards podem vir. Os mesmos quatro do aplicativo. */
export type CreateSource = 'topic' | 'text' | 'pdf' | 'photo';

/**
 * PDF e foto passam por uma conversa antes de gerar (`briefing.ts`):
 * escolher → subir → a IA ler → conversar. Se a leitura falhar, a tela cai
 * num pedido simples e ainda dá para gerar.
 */
export type UploadStage = 'pick' | 'uploading' | 'reading' | 'brief' | 'fallback';

/** §7.2 — o teto do servidor. Descobrir depois de subir 40 MB é a pior hora. */
const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

/** §7.2 — o que `presign_upload` assina. Qualquer outro tipo volta 415. */
const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

/**
 * Criar conteúdo, começando pela IA.
 *
 * A ordem é a tese: descrever o que se quer aprender é a primeira coisa que a
 * tela pede, e escrever à mão é o caminho ao lado. Antes de o aplicativo mudar,
 * criar um baralho era um campo "Nome" — o que produzia um baralho vazio e
 * transferia todo o trabalho para a pessoa. Um nome não é conteúdo.
 *
 * **O baralho e os cards nascem juntos.** Não se escolhe um destino porque
 * ainda não existe destino: o que a pessoa descreve vira o nome do baralho e o
 * assunto da geração na mesma ação.
 *
 * A cota aparece **antes** de qualquer campo. O plano grátis é uma geração para
 * a vida da conta (§7.7.1), e uma interface que só conta isso depois de gasto
 * tirou algo que a pessoa não sabia que tinha.
 *
 * As quatro origens são as mesmas do aplicativo, e a razão é §1: as superfícies
 * são várias, mas o produto é um. Uma pessoa que mandou um PDF pelo celular e
 * abre o navegador não deve encontrar um lugar que só aceita digitar.
 */
@Component({
  selector: 'app-create',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, RouterLink, BriefingTalk, Paywall],
  styleUrl: './create.css',
  template: `
    <div class="split">
      <div class="form">
        <h1>{{ heading() }}</h1>
        <p class="hint">{{ hint() }}</p>

        <!-- As origens vêm antes do campo: qual é o material decide o que a
             tela pede em seguida, e descobrir isso depois de digitar um
             parágrafo é descobrir tarde. -->
        <div class="sources" role="tablist" aria-label="De onde vêm os cards">
          @for (option of sources; track option.value) {
            <button
              type="button"
              role="tab"
              [attr.aria-selected]="source() === option.value"
              [class.on]="source() === option.value"
              [class.locked]="locked(option.value)"
              [attr.aria-label]="locked(option.value) ? option.label + ' (planos pagos)' : null"
              (click)="choose(option.value)"
            >
              @if (locked(option.value)) {
                <svg class="lock" viewBox="0 0 24 24" aria-hidden="true">
                  <path
                    d="M7 11V8a5 5 0 0 1 10 0v3M6 11h12a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1z"
                  />
                </svg>
              }
              <!-- Ícone acima do rótulo, como os quatro azulejos do
                   aplicativo. Eram pílulas só de texto aqui e azulejos com
                   glifo lá: mesmo passo, mesmo produto, duas linguagens. -->
              <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="option.icon" /></svg>
              <span>{{ option.label }}</span>
            </button>
          }
        </div>

        @switch (source()) {
          @case ('topic') {
            <textarea
              [(ngModel)]="subject"
              [maxLength]="topicMax"
              rows="3"
              autofocus
              placeholder="Ex.: Revolução Gloriosa e o parlamentarismo inglês"
              aria-label="Assunto"
            ></textarea>

            <!-- Exemplos concretos, não categorias: "História" é vago e produz
                 cards vagos. Mostrar recortes ensina mais que qualquer texto de
                 ajuda. -->
            <ul class="examples">
              @for (example of examples; track example) {
                <li>
                  <button type="button" (click)="subject.set(example)">{{ example }}</button>
                </li>
              }
            </ul>
          }

          @case ('text') {
            <textarea
              [(ngModel)]="material"
              [maxLength]="topicMax"
              rows="10"
              autofocus
              placeholder="Cole aqui o trecho da apostila, o resumo da aula ou as suas anotações. O Mnemos extrai os cards do que está escrito, sem inventar o que não está."
              aria-label="Texto colado"
            ></textarea>
            @if (charsLeft() !== null) {
              <p class="counter" [class.over]="charsLeft()! < 0">{{ counterLine() }}</p>
            }
          }

          @default {
            @if (file() && stage() !== 'pick') {
              <div class="file-row">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="fileIcon()" /></svg>
                <span class="name">{{ file()!.name }}</span>
                <span class="size mn-mono">{{ sizeLabel(file()!.size) }}</span>
                <button type="button" class="change" [disabled]="busy()" (click)="resetUpload()">
                  Trocar
                </button>
              </div>

              @switch (stage()) {
                @case ('brief') {
                  <app-briefing
                    [brief]="briefing()!"
                    [round]="round()"
                    [thinking]="refining()"
                    [source]="uploadSource()"
                    (changed)="choice.set($event)"
                    (refine)="refineBrief($event)"
                  />
                }
                @case ('fallback') {
                  <div class="fallback">
                    <p>{{ fallbackReason() }}</p>
                    <label>
                      <span>O que é importante para você neste material?</span>
                      <textarea
                        rows="3"
                        maxlength="2000"
                        placeholder="Ex.: só o capítulo 4; é para a prova da OAB; foque nos prazos."
                        [ngModel]="fallbackFocus()"
                        (ngModelChange)="fallbackFocus.set($event)"
                      ></textarea>
                    </label>
                    <button type="button" class="link" (click)="startBriefing()">
                      Tentar ler de novo
                    </button>
                  </div>
                }
                @default {
                  <div class="reading" role="status">
                    <span class="avatar" aria-hidden="true"></span>
                    <div>
                      <p>{{ stage() === 'uploading' ? 'Enviando o arquivo…' : readingLine() }}</p>
                      <span class="bar"></span>
                      <span class="bar short"></span>
                    </div>
                  </div>
                }
              }
            } @else {
              <!-- Soltar o arquivo na página é o gesto nativo do navegador, e o
                 botão continua ali para quem prefere o seletor. Um só dos dois
                 deixaria metade das pessoas sem o caminho que conhece. -->
              <label
                class="drop"
                [class.over]="dragging()"
                (dragover)="onDragOver($event)"
                (dragleave)="dragging.set(false)"
                (drop)="onDrop($event)"
              >
                <input
                  type="file"
                  [accept]="accept()"
                  (change)="onPick($event)"
                  [attr.aria-label]="source() === 'pdf' ? 'Escolher PDF' : 'Escolher foto'"
                />
                @if (file(); as chosen) {
                  <span class="name">{{ chosen.name }}</span>
                  <span class="size mn-mono">{{ sizeLabel(chosen.size) }}</span>
                } @else {
                  <span class="name">{{
                    source() === 'pdf' ? 'Escolha um PDF' : 'Escolha uma foto do seu material'
                  }}</span>
                  <span class="size">
                    {{
                      source() === 'pdf'
                        ? 'Arraste o arquivo aqui, ou clique para procurar. Até 25 MB.'
                        : 'JPEG, PNG ou WebP. Arraste aqui, ou clique para procurar.'
                    }}
                  </span>
                }
              </label>
            }
          }
        }

        <div class="refine">
          <div>
            <p class="eyebrow mn-mono">Quantos cards</p>
            <div class="counts">
              @for (option of countOptions; track option) {
                <button type="button" [class.on]="count() === option" (click)="count.set(option)">
                  {{ option }}
                </button>
              }
            </div>
          </div>
          <div>
            <p class="eyebrow mn-mono">Nível</p>
            <div class="counts">
              @for (option of levels; track option.value) {
                <button
                  type="button"
                  [class.on]="level() === option.value"
                  (click)="level.set(option.value)"
                >
                  {{ option.label }}
                </button>
              }
            </div>
          </div>
        </div>

        @if (problem(); as message) {
          <p class="problem" role="status">
            {{ message }}
            @if (needsCredits()) {
              <a class="to-wallet" routerLink="/carteira">Ver planos e créditos</a>
            }
          </p>
        }

        <div class="actions">
          @if (spent()) {
            <a class="primary" routerLink="/configuracoes">Assinar para gerar</a>
          } @else {
            <button
              class="primary"
              type="button"
              [disabled]="!ready() || busy()"
              (click)="generate()"
            >
              {{ busyLabel() }}
            </button>
          }
          <!-- O caminho grátis nunca some. Escrever à mão é livre, sempre, e uma
               tela que esconde isso quando o dinheiro entra em jogo está
               mentindo. -->
          <button class="secondary" type="button" (click)="writeByHand()">Escrever eu mesmo</button>
        </div>
        <p class="foot">
          {{ ready() ? costLine() : missing() }}
        </p>

        <!-- No celular a coluna da prévia não cabe ao lado; um exemplo só, que
             abre quando a pessoa quer, no lugar de uma coluna inteira embaixo. -->
        <details class="example">
          <summary>Ver um exemplo de card</summary>
          <div class="example-card">
            <p class="front">{{ samples[0].front }}</p>
            <p class="back">{{ samples[0].back }}</p>
            <p class="note">
              Uma ideia por card. Você aprova um por um antes de entrar no baralho.
            </p>
          </div>
        </details>
      </div>

      <!-- A coluna da direita mostra o formato antes de gastar a geração:
           saber o que vai sair é o que faz alguém escrever um recorte melhor. -->
      <aside class="preview">
        <p class="eyebrow mn-mono">Prévia do que vai sair</p>
        <p class="quota mn-mono">{{ quotaLine() }}</p>
        <ul>
          @for (sample of samples; track sample.front) {
            <li>
              <p class="front">{{ sample.front }}</p>
              <p class="back">{{ sample.back }}</p>
            </li>
          }
        </ul>
        <p class="note">
          Exemplo do formato. Os cards reais aparecem aqui para você aprovar um por um.
        </p>
      </aside>
    </div>
    @if (paywall(); as reason) {
      <app-paywall
        [reason]="reason"
        [subject]="paywallSubject()"
        [cards]="reason === 'decks' ? 0 : count()"
        (closed)="paywall.set(null)"
      />
    }
  `,
})
export class Create {
  /** As quantidades do canvas — quatro escolhas em vez de um slider. */
  protected readonly countOptions = [8, 12, 20, 50];

  /**
   * As quatro origens, com o mesmo glifo que o aplicativo usa em cada uma.
   *
   * Os caminhos são traçados aqui em vez de virem de uma biblioteca de ícones:
   * são quatro, e uma dependência inteira para quatro formas é peso que a
   * página carrega em toda visita.
   */
  protected readonly sources: { value: CreateSource; label: string; icon: string }[] = [
    {
      value: 'topic',
      label: 'Tópico',
      icon: 'M12 3l1.8 4.7L18.5 9.5 13.8 11.3 12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3zm6 10l.9 2.3 2.3.9-2.3.9-.9 2.3-.9-2.3-2.3-.9 2.3-.9.9-2.3z',
    },
    {
      value: 'text',
      label: 'Texto colado',
      icon: 'M4 6h16M4 11h16M4 16h10',
    },
    {
      value: 'pdf',
      label: 'PDF',
      icon: 'M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm7 0v6h5M9 13h6M9 17h4',
    },
    {
      value: 'photo',
      label: 'Foto',
      icon: 'M4 8h3l1.5-2h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1zm8 3.2a3.3 3.3 0 1 0 0 6.6 3.3 3.3 0 0 0 0-6.6z',
    },
  ];

  /** O formato, não o conteúdo: cards curtos, uma ideia cada. */
  protected readonly samples = [
    {
      front: 'Por que existem as estações do ano?',
      back: 'Pela inclinação do eixo da Terra, que muda o ângulo com que o Sol chega a cada hemisfério.',
    },
    {
      front: 'Em que ano o Brasil declarou a independência?',
      back: 'Em 1822, com Dom Pedro I, às margens do riacho Ipiranga.',
    },
    {
      front: 'O que a fotossíntese libera além de glicose?',
      back: 'Oxigênio, que vem da quebra das moléculas de água.',
    },
  ];

  private readonly generation = inject(Generation);
  private readonly credits = inject(Credits);
  private readonly store = inject(Store);
  private readonly sync = inject(Sync);
  private readonly router = inject(Router);

  protected readonly topicMax = TOPIC_MAX_CHARS;

  protected readonly source = signal<CreateSource>('topic');
  protected readonly subject = signal('');
  protected readonly material = signal('');
  protected readonly file = signal<{
    name: string;
    blob: File;
    contentType: string;
    size: number;
  } | null>(null);
  protected readonly dragging = signal(false);

  // A conversa de PDF e foto.
  protected readonly stage = signal<UploadStage>('pick');
  protected readonly uploadKey = signal<string | null>(null);
  protected readonly briefing = signal<Briefing | null>(null);
  protected readonly round = signal(1);
  protected readonly refining = signal(false);
  protected readonly choice = signal<BriefingChoice | null>(null);
  protected readonly fallbackFocus = signal('');
  protected readonly fallbackReason = signal('');
  /** Cada arquivo novo invalida o que ainda estava em voo para o anterior. */
  private attempt = 0;
  protected readonly level = signal('intermediario');
  protected readonly count = signal(12);
  protected readonly busy = signal(false);
  protected readonly problem = signal<string | null>(null);
  protected readonly remaining = signal<number | null>(null);

  protected readonly levels = [
    { value: 'basico', label: 'Básico' },
    { value: 'intermediario', label: 'Médio' },
    { value: 'avancado', label: 'Avançado' },
  ];

  protected readonly examples = [
    'Revolução Gloriosa de 1688',
    'Ciclo de Krebs',
    'Controle de constitucionalidade',
    'Present perfect em inglês',
    'Farmacologia dos beta-bloqueadores',
    'Teorema de Bayes',
  ];

  /**
   * O título muda com a origem porque a pergunta muda.
   *
   * "O que você quer aprender?" sobre um PDF já escolhido não faz sentido: o
   * assunto é o arquivo, e o que resta decidir é o formato.
   */
  protected readonly heading = computed(
    () =>
      ({
        topic: 'O que você quer aprender?',
        text: 'Cole o seu material',
        pdf: 'Mande o seu PDF',
        photo: 'Fotografe o seu material',
      })[this.source()],
  );

  protected readonly hint = computed(
    () =>
      ({
        topic: 'Descreva o assunto. Quanto mais estreito o recorte, melhores os cards.',
        text: 'Os cards saem só do que está escrito aqui. O Mnemos não inventa nada.',
        pdf: 'Uma apostila, um artigo, um capítulo. Os cards saem do conteúdo do arquivo.',
        photo: 'Uma página do caderno ou do livro. Texto nítido e página plana lêem melhor.',
      })[this.source()],
  );

  protected readonly accept = computed(() =>
    this.source() === 'pdf' ? 'application/pdf' : PHOTO_TYPES.join(','),
  );

  protected readonly ready = computed(() => {
    switch (this.source()) {
      case 'topic':
        return this.subject().trim().length > 0;
      case 'text':
        return this.material().trim().length > 0 && this.material().length <= this.topicMax;
      default:
        return (
          this.file() !== null &&
          this.uploadKey() !== null &&
          (this.stage() === 'fallback' ||
            (this.stage() === 'brief' && !this.refining() && !this.choice()?.tooManyPages))
        );
    }
  });

  protected readonly uploadSource = computed<'pdf' | 'photo'>(() =>
    this.source() === 'photo' ? 'photo' : 'pdf',
  );

  protected readonly readingLine = computed(() =>
    this.source() === 'pdf' ? 'Lendo o seu PDF…' : 'Olhando a sua foto…',
  );

  protected readonly fileIcon = computed(
    () => this.sources.find((option) => option.value === this.source())?.icon ?? '',
  );

  /** O que ainda falta para o botão acender — dito no lugar da frase genérica. */
  protected readonly missing = computed(() => {
    const source = this.source();
    if ((source === 'pdf' || source === 'photo') && this.file()) {
      if (this.stage() === 'brief' && this.choice()?.tooManyPages) {
        return 'Escolha as partes do PDF para continuar.';
      }
      return this.stage() === 'uploading' ? 'Enviando o arquivo…' : 'Lendo o material…';
    }
    return {
      topic: 'Escreva o assunto para continuar.',
      text: 'Cole o texto para continuar.',
      pdf: 'Escolha um PDF para continuar.',
      photo: 'Escolha uma foto para continuar.',
    }[source];
  });

  protected readonly busyLabel = computed(() => {
    if (!this.busy()) return `Gerar ${this.count()} cards`;
    return 'Criando…';
  });

  /**
   * Quanto ainda cabe — só perto do teto.
   *
   * Um contador permanente sobre um limite de vinte mil é ruído: ninguém cola
   * um parágrafo e se preocupa com ele. Perto da régua o número passa a ser a
   * única informação que evita um erro do servidor.
   */
  protected readonly charsLeft = computed(() => {
    const left = this.topicMax - this.material().length;
    return left <= 2000 ? left : null;
  });

  protected readonly counterLine = computed(() => {
    const left = this.charsLeft() ?? 0;
    if (left < 0) {
      return `Passou do limite em ${-left} caracteres. Divida o material em duas gerações.`;
    }
    return `${left} caracteres restantes.`;
  });

  protected readonly spent = computed(() => this.remaining() === 0);

  /** "beta": gerações sem cota para quem tem conta, enquanto o beta durar. */
  protected readonly plan = signal<string | null>(null);
  protected readonly needsCredits = signal(false);

  /** Plano grátis: até N baralhos. Criar mais leva para os planos. */
  protected readonly atDeckLimit = computed(() => {
    const limit = this.credits.wallet()?.deck_limit;
    return limit != null && this.store.liveDecks().length >= limit;
  });

  /** O paywall aberto, e por quê. Fechar não apaga nada do que foi escrito. */
  protected readonly paywall = signal<PaywallReason | null>(null);
  protected readonly paywallSubject = computed(() =>
    this.source() === 'topic' ? this.subject() : this.deckName(),
  );

  /**
   * Para antes de criar o baralho: sem isso, uma recusa deixaria um baralho
   * vazio. No lugar de um aviso, o paywall, com o que a pessoa pediu.
   */
  private blockedByPlan(generating: boolean): boolean {
    const w = this.credits.wallet();
    if (this.atDeckLimit()) {
      this.paywall.set('decks');
      return true;
    }
    if (generating && w) {
      // Grátis: só de um assunto, e com algum saldo (zero espera a renovação).
      if (w.tier === 'gratis' && (this.locked(this.source()) || w.total_left === 0)) {
        this.paywall.set('ai');
        return true;
      }
      if (!w.has_plan && w.extra_left === 0) {
        this.paywall.set('ai');
        return true;
      }
      // Com plano, só a leitura do PDF/foto precisa de saldo; cards a mais
      // não travam ninguém.
      if (w.total_left < requiredToGenerate(this.source(), this.choice()?.ranges)) {
        this.paywall.set('credits');
        return true;
      }
    }
    return false;
  }

  /** O que acontece ao gerar. O gasto aparece no extrato da Carteira. */
  protected readonly costLine = computed(() => {
    const w = this.credits.wallet();
    const base = 'Nada vira card sem você aprovar, um por vez.';
    if (this.atDeckLimit())
      return `O plano grátis tem até ${w?.deck_limit} baralhos. Toque em Gerar para ver os planos.`;
    if (!w) return base;
    const left = w.total_left;
    if (w.tier === 'gratis' && left === 0)
      return `Seus ${w.plan_total} créditos do mês acabaram. Renovam em 1º, ou assine um plano.`;
    if (!w.has_plan && left === 0)
      return 'A IA está nos planos pagos. Toque em Gerar para escolher o seu.';
    if (left < requiredToGenerate(this.source(), this.choice()?.ranges))
      return 'Seu saldo de créditos não dá para ler este arquivo. Toque em Gerar para abastecer.';
    return base;
  });

  protected readonly quotaLine = computed(() => {
    if (this.plan() === 'beta') {
      const w = this.credits.wallet();
      return w ? `${w.total_left} créditos de IA` : 'Plano com IA no beta';
    }
    const left = this.remaining();
    // Offline a resposta honesta é "não sei", e o app não pode chutar a favor
    // nem contra a pessoa.
    if (left === null || left < 0) return 'Verificando sua cota…';
    if (left === 0) return 'Sua geração grátis já foi usada';
    return left === 1 ? '1 geração grátis disponível' : `${left} gerações disponíveis`;
  });

  constructor() {
    void this.loadQuota();
    void this.credits.refresh();
  }

  private async loadQuota(): Promise<void> {
    try {
      const quota = await this.generation.quota();
      this.plan.set(quota.plan);
      this.remaining.set(quota.remaining);
    } catch {
      this.remaining.set(-1);
    }
  }

  /** No plano grátis só se gera de um assunto; o resto tem cadeado. */
  protected locked(source: CreateSource): boolean {
    return this.credits.wallet()?.tier === 'gratis' && source !== 'topic';
  }

  protected choose(source: CreateSource): void {
    if (this.locked(source)) {
      this.paywall.set('ai');
      return;
    }
    if (source === this.source()) return;
    this.source.set(source);
    this.problem.set(null);
    // O arquivo escolhido não sobrevive à troca de origem: um PDF pendurado
    // enquanto a tela mostra "Foto" é a mesma contradição de sempre — a tela
    // dizendo uma coisa e o botão fazendo outra.
    this.resetUpload();
  }

  /** Volta ao seletor de arquivo, esquecendo a conversa do anterior. */
  protected resetUpload(): void {
    this.attempt++;
    this.file.set(null);
    this.stage.set('pick');
    this.uploadKey.set(null);
    this.briefing.set(null);
    this.round.set(1);
    this.refining.set(false);
    this.choice.set(null);
    this.fallbackFocus.set('');
  }

  protected onDragOver(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(true);
  }

  protected onDrop(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(false);
    const dropped = event.dataTransfer?.files?.[0];
    if (dropped) this.accept_(dropped);
  }

  protected onPick(event: Event): void {
    const picked = (event.target as HTMLInputElement).files?.[0];
    if (picked) this.accept_(picked);
  }

  /**
   * Aceita o arquivo, ou explica por que não.
   *
   * As duas recusas acontecem aqui e não no servidor de propósito: tamanho e
   * tipo são verificáveis no navegador, e subir 40 MB para ouvir "grande
   * demais" gasta o tempo de quem mandou.
   */
  private accept_(file: File): void {
    const wanted = this.source() === 'pdf' ? ['application/pdf'] : PHOTO_TYPES;
    // Alguns sistemas entregam um PDF sem `type`; o sufixo decide então.
    const type = file.type || (file.name.toLowerCase().endsWith('.pdf') ? 'application/pdf' : '');

    if (!wanted.includes(type)) {
      this.file.set(null);
      this.problem.set(
        this.source() === 'pdf'
          ? 'Esse arquivo não é um PDF. Escolha um .pdf, ou use a origem Foto.'
          : 'Formato de imagem não aceito. Use JPEG, PNG ou WebP.',
      );
      return;
    }

    if (file.size > MAX_UPLOAD_BYTES) {
      const failure = failureForCode('file_too_large');
      this.file.set(null);
      this.problem.set(`${failure.title}. ${failure.detail}`);
      return;
    }

    this.problem.set(null);
    this.file.set({ name: file.name, blob: file, contentType: type, size: file.size });
    this.uploadKey.set(null);
    void this.startBriefing();
  }

  /**
   * Sobe o arquivo e pede a primeira leitura, sem esperar um clique: escolher
   * o arquivo já é dizer "é este".
   */
  protected async startBriefing(): Promise<void> {
    const chosen = this.file();
    if (!chosen) return;
    const attempt = ++this.attempt;
    this.problem.set(null);

    let key = this.uploadKey();
    if (!key) {
      this.stage.set('uploading');
      try {
        const target = await this.generation.createUpload(chosen.contentType);
        await this.generation.upload(target.url, chosen.blob, chosen.contentType);
        key = target.upload_key;
      } catch (e) {
        if (attempt !== this.attempt) return;
        const failure = failureForError(e);
        this.stage.set('pick');
        this.file.set(null);
        this.problem.set(`${failure.title}. ${failure.detail}`);
        return;
      }
      if (attempt !== this.attempt) return;
      this.uploadKey.set(key);
    }

    this.stage.set('reading');
    try {
      const brief = await this.generation.briefing({
        sourceType: this.uploadSource(),
        uploadKey: key,
      });
      if (attempt !== this.attempt) return;
      this.applyBriefing(brief, 1);
    } catch {
      if (attempt !== this.attempt) return;
      this.toFallback('Não consegui ler o material agora, mas dá para gerar assim mesmo.');
    }
  }

  /** A segunda rodada: a IA relê com as respostas e fecha o foco. */
  protected async refineBrief(choice: BriefingChoice): Promise<void> {
    const key = this.uploadKey();
    if (!key || this.refining()) return;
    const attempt = this.attempt;
    this.refining.set(true);
    try {
      const brief = await this.generation.briefing({
        sourceType: this.uploadSource(),
        uploadKey: key,
        round: 2,
        answers: choice.answers,
        note: choice.note,
      });
      if (attempt !== this.attempt) return;
      this.applyBriefing(brief, 2);
    } catch {
      // A primeira leitura continua na tela, e as respostas entram no foco
      // mesmo sem a segunda rodada: nada se perde.
      if (attempt === this.attempt) {
        this.problem.set('Não consegui ajustar agora. Suas respostas entram assim mesmo.');
      }
    } finally {
      if (attempt === this.attempt) this.refining.set(false);
    }
  }

  private applyBriefing(brief: Briefing, round: number): void {
    if (brief.refused) {
      this.toFallback(brief.summary);
      return;
    }
    this.briefing.set(brief);
    this.round.set(round);
    this.stage.set('brief');
    // A quantidade sugerida vira a escolha mais próxima entre as quatro.
    const nearest = this.countOptions.reduce((best, option) =>
      Math.abs(option - brief.suggested_count) < Math.abs(best - brief.suggested_count)
        ? option
        : best,
    );
    this.count.set(nearest);
  }

  private toFallback(reason: string): void {
    this.fallbackReason.set(reason);
    this.stage.set('fallback');
  }

  protected sizeLabel(bytes: number): string {
    const mb = bytes / (1024 * 1024);
    return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  protected async generate(): Promise<void> {
    if (!this.ready() || this.busy()) return;
    this.problem.set(null);
    if (this.blockedByPlan(true)) return;

    this.busy.set(true);

    // O arquivo já subiu na conversa — antes de o baralho nascer. Na ordem
    // inversa, um 415 ou uma queda no meio do upload deixaria para trás um
    // baralho vazio que a pessoa não pediu.
    const uploadKey = this.uploadKey() ?? undefined;
    const fromFile = this.source() === 'pdf' || this.source() === 'photo';
    const focus = fromFile
      ? (this.stage() === 'fallback' ? this.fallbackFocus() : (this.choice()?.focus ?? '')).trim()
      : undefined;
    const pageRanges = this.source() === 'pdf' ? this.choice()?.ranges : undefined;

    const name = this.deckName();
    const deckId = this.store.createDeck(name);

    // O servidor recusa gerar dentro de um baralho que não conhece (§7.3), e
    // este acabou de nascer neste navegador. Empurrar faz parte da mesma ação:
    // sem isso a pessoa vê "algo deu errado" por um detalhe de sincronização
    // que não é dela.
    await this.sync.syncNow();

    try {
      const job = await this.generation.create({
        sourceType: this.source(),
        targetDeckId: deckId,
        // §7.3 — o material colado viaja no mesmo campo do assunto; o que muda
        // o comportamento do servidor é o `source_type`.
        topic: this.source() === 'text' ? this.material().trim() : this.textTopic(),
        uploadKey,
        requestedCount: this.count(),
        level: this.level(),
        focus: focus || undefined,
        pageRanges,
      });
      await this.router.navigate(['/gerar', job.id], { queryParams: { deck: deckId } });
    } catch (e) {
      this.busy.set(false);
      const failure = failureForError(e);
      // O baralho **fica**. Apagar o trabalho de alguém porque o servidor disse
      // 402 seria punir a pessoa por uma decisão comercial nossa, e escrever
      // cards à mão nele continua livre.
      this.needsCredits.set(!!failure.needsCredits);
      if (failure.needsCredits)
        this.paywall.set(
          e instanceof ApiError &&
            (e.code === 'ai_plan_required' ||
              e.code === 'source_requires_plan' ||
              this.credits.wallet()?.tier === 'gratis')
            ? 'ai'
            : 'credits',
        );
      this.problem.set(
        failure.showsPaywall || failure.needsCredits
          ? `${failure.title}. O baralho "${name}" foi criado, e você pode escrever os cards à mão.`
          : `${failure.title}. ${failure.detail}`,
      );
      if (failure.showsPaywall) this.remaining.set(0);
    }
  }

  /** Só as origens de texto mandam `topic`; PDF e foto mandam a chave do upload. */
  private textTopic(): string | undefined {
    return this.source() === 'topic' ? this.subject().trim() : undefined;
  }

  /**
   * O nome do baralho, sem perguntar duas vezes.
   *
   * Cada origem já disse do que trata: o assunto digitado, as primeiras
   * palavras do texto colado, o nome do arquivo. Um campo "Nome do baralho"
   * aqui seria pedir de novo o que a pessoa acabou de dar.
   */
  private deckName(): string {
    switch (this.source()) {
      case 'topic':
        return deckNameFrom(this.subject());
      case 'text':
        return deckNameFrom(this.material());
      default: {
        const name = this.file()?.name ?? '';
        const withoutExtension = name.replace(/\.[^.]+$/, '');
        return deckNameFrom(withoutExtension) || 'Novo baralho';
      }
    }
  }

  protected async writeByHand(): Promise<void> {
    this.problem.set(null);
    if (this.blockedByPlan(false)) return;
    const subject = this.subject().trim();
    const id = this.store.createDeck(subject.length > 0 ? deckNameFrom(subject) : 'Novo baralho');
    await this.sync.syncNow();
    await this.router.navigate(['/biblioteca', id]);
  }
}

/**
 * O nome do baralho sai do que a pessoa escreveu, sem perguntar duas vezes.
 *
 * Espaço em branco vira um espaço só: o campo aceita várias linhas, e um `\n`
 * no meio do nome quebraria a lista da biblioteca, que reserva uma linha por
 * baralho. O corte é em palavra, nunca no meio de uma.
 */
export function deckNameFrom(subject: string): string {
  const trimmed = subject.replace(/\s+/g, ' ').trim();
  if (trimmed.length <= 42) return trimmed;
  const cut = trimmed.slice(0, 42);
  const lastSpace = cut.lastIndexOf(' ');
  return `${lastSpace > 20 ? cut.slice(0, lastSpace) : cut}…`;
}
