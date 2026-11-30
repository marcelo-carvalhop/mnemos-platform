import type { Routes } from '@angular/router';

/** `/admin`, carregado só quando alguém abre essa URL. O servidor decide quem entra. */
export const ADMIN_ROUTES: Routes = [
  {
    path: '',
    loadComponent: () => import('./admin-shell').then((m) => m.AdminShell),
    children: [
      { path: '', loadComponent: () => import('./overview').then((m) => m.AdminOverview) },
      { path: 'contas', loadComponent: () => import('./accounts').then((m) => m.AdminAccounts) },
      { path: 'contas/:id', loadComponent: () => import('./account').then((m) => m.AdminAccount) },
      {
        path: 'pagamentos',
        loadComponent: () => import('./payments').then((m) => m.AdminPayments),
      },
      { path: 'convites', loadComponent: () => import('./invites').then((m) => m.AdminInvites) },
      { path: 'cupons', loadComponent: () => import('./coupons').then((m) => m.AdminCoupons) },
      { path: 'registro', loadComponent: () => import('./audit').then((m) => m.AdminAudit) },
    ],
  },
];
