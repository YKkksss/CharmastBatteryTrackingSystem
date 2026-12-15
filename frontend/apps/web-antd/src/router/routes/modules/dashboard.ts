import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

const routes: RouteRecordRaw[] = [
  {
    name: 'PersonalProfile',
    path: '/manage/me/security',
    component: () => import('#/views/account/profile.vue'),
    meta: {
      authority: ['admin', 'editor'],
      hideInMenu: true,
      title: $t('account-security.profile'),
    },
  },
  {
    name: 'Workspace',
    path: '/dashboard/workspace',
    component: () => import('#/views/dashboard/overview.vue'),
    meta: {
      authority: ['page.workspace'],
      affixTab: true,
      icon: 'lucide:layout-dashboard',
      order: 10,
      title: $t('page.dashboard.workspace'),
    },
  },
  {
    name: 'BrandPublicProfile',
    path: '/manage/brands/:brandId/profile',
    component: () => import('#/views/dashboard/workspace/profile-page.vue'),
    meta: {
      authority: ['page.brands'],
      activePath: '/manage/brands',
      fullPathKey: false,
      hideInMenu: true,
      title: $t('page.brand.details'),
    },
  },
  {
    name: 'BrandPageTemplate',
    path: '/manage/brands/:brandId/templates',
    redirect: (to) => ({
      name: 'BrandManagement',
      query: { ...to.query, template: to.params.brandId },
    }),
    meta: {
      authority: ['page.brands'],
      hideInBreadcrumb: true,
      hideInMenu: true,
      hideInTab: true,
      title: $t('page.brand.scanTemplate'),
    },
  },
  {
    name: 'BrandManagement',
    path: '/manage/brands',
    component: () => import('#/views/dashboard/workspace/index.vue'),
    meta: {
      authority: ['page.brands'],
      fullPathKey: false,
      icon: 'lucide:building-2',
      order: 12,
      title: $t('page.brand.workspaceTitle'),
    },
  },
  {
    name: 'LegacyDashboard',
    path: '/dashboard',
    redirect: '/dashboard/workspace',
    meta: {
      authority: ['page.workspace'],
      hideInBreadcrumb: true,
      hideInMenu: true,
      hideInTab: true,
      title: $t('page.dashboard.workspace'),
    },
  },
];

export default routes;
