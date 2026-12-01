import { inject } from '@angular/core';
import { Router, type CanMatchFn, type Routes } from '@angular/router';
import { Session } from './core/session';

/**
 * Quem não entrou vê a landing; quem entrou vê o aplicativo.
 *
 * `CanMatch` e não `CanActivate`: com `CanMatch` a rota simplesmente não casa e
 * o roteador segue para a próxima, o que deixa `''` servir duas telas
 * diferentes sem um redirecionamento visível piscando na frente da pessoa.
 */
const signedIn: CanMatchFn = () => inject(Session).signedIn();

const signedOut: CanMatchFn = () => {
  const session = inject(Session);
  if (session.signedIn()) return inject(Router).createUrlTree(['/hoje']);
  return true;
};

// Tudo em lazy: quem chega na landing não deve baixar a tela de estudo, e é o
// que mantém o primeiro carregamento pequeno.
export const routes: Routes = [
  // Públicas, com ou sem sessão: são lidas antes de criar a conta e depois.
  // Antes das rotas vazias de propósito: a guarda de quem não entrou manda
  // quem tem sessão para /hoje, e ela roda antes de qualquer rota abaixo dela.
  {
    path: 'privacidade',
    loadComponent: () => import('./features/legal/legal').then((m) => m.Privacy),
  },
  {
    path: 'termos',
    loadComponent: () => import('./features/legal/legal').then((m) => m.Terms),
  },
  {
    // Painel da equipe. Quem não é admin recebe 404 do servidor e volta para
    // Hoje; quem não entrou cai no `**` lá embaixo, como qualquer URL estranha.
    path: 'admin',
    canMatch: [signedIn],
    loadChildren: () => import('./features/admin/admin.routes').then((m) => m.ADMIN_ROUTES),
  },
  {
    path: '',
    canMatch: [signedIn],
    loadComponent: () => import('./shell/shell').then((m) => m.Shell),
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'hoje' },
      { path: 'hoje', loadComponent: () => import('./features/today/today').then((m) => m.Today) },
      {
        path: 'estudar',
        loadComponent: () => import('./features/study/study').then((m) => m.Study),
      },
      {
        path: 'biblioteca',
        loadComponent: () => import('./features/library/library').then((m) => m.Library),
      },
      {
        path: 'biblioteca/:deckId',
        loadComponent: () => import('./features/library/deck').then((m) => m.Deck),
      },
      {
        path: 'criar',
        loadComponent: () => import('./features/create/create').then((m) => m.Create),
      },
      {
        path: 'gerar/:jobId',
        loadComponent: () => import('./features/create/generating').then((m) => m.Generating),
      },
      {
        path: 'aprovar/:jobId',
        loadComponent: () => import('./features/create/approval').then((m) => m.Approval),
      },
      {
        path: 'provas',
        loadComponent: () => import('./features/provas/provas').then((m) => m.Provas),
      },
      {
        path: 'provas/comecar',
        loadComponent: () => import('./features/provas/setup').then((m) => m.ProvasSetup),
      },
      {
        path: 'provas/escolher',
        loadComponent: () => import('./features/provas/choose').then((m) => m.ProvasChoose),
      },
      {
        path: 'provas/sessao/:sessionId',
        loadComponent: () => import('./features/provas/session').then((m) => m.ProvasSession),
      },
      {
        path: 'provas/raio-x',
        loadComponent: () => import('./features/provas/insights').then((m) => m.ProvasProfile),
      },
      {
        path: 'provas/prontidao',
        loadComponent: () => import('./features/provas/insights').then((m) => m.ProvasReadiness),
      },
      {
        path: 'provas/pesos',
        loadComponent: () => import('./features/provas/adjust').then((m) => m.ProvasWeights),
      },
      {
        path: 'provas/ajustes',
        loadComponent: () => import('./features/provas/adjust').then((m) => m.ProvasSettings),
      },
      {
        path: 'progresso',
        loadComponent: () => import('./features/progress/progress').then((m) => m.Progress),
      },
      {
        path: 'carteira',
        loadComponent: () => import('./features/wallet/wallet').then((m) => m.WalletPage),
      },
      {
        path: 'dispositivo',
        loadComponent: () => import('./features/device/device').then((m) => m.Device),
      },
      {
        path: 'configuracoes',
        loadComponent: () => import('./features/settings/settings').then((m) => m.Settings),
      },
    ],
  },
  {
    path: '',
    canMatch: [signedOut],
    loadComponent: () => import('./features/landing/landing').then((m) => m.Landing),
  },
  {
    path: 'entrar',
    loadComponent: () => import('./features/landing/sign-in').then((m) => m.SignIn),
  },
  {
    // O terminal e-ink (esgotado, com "Avise-me"), ligado pelo rodapé da landing.
    path: 'terminal',
    loadComponent: () => import('./features/landing/terminal').then((m) => m.TerminalPage),
  },
  {
    path: 'esqueci-senha',
    loadComponent: () => import('./features/landing/password').then((m) => m.ForgotPassword),
  },
  {
    // O link do e-mail de senha nova. Sem guarda, como a confirmação.
    path: 'redefinir-senha',
    loadComponent: () => import('./features/landing/password').then((m) => m.ResetPassword),
  },
  // Uma URL desconhecida volta para a raiz, e a raiz já decide entre a landing
  // e o aplicativo pelos `canMatch` acima.
  //
  // `redirectTo` **não** pode vir com `canMatch` (NG04014): redirecionamento
  // acontece antes dos guardas, e o Angular recusa a configuração inteira em
  // vez de escolher um dos dois. O erro derruba o roteador inteiro — a tela
  // fica em branco, não só esta rota.
  { path: '**', redirectTo: '' },
];
