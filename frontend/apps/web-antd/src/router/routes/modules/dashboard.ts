import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

const routes: RouteRecordRaw[] = [
  {
    name: 'Workspace',
    path: '/dashboard/workspace',
    component: () => import('#/views/dashboard/workspace/index.vue'),
    meta: {
      affixTab: true,
      icon: 'lucide:layout-dashboard',
      order: 10,
      title: $t('page.dashboard.workspace'),
    },
  },
  {
    name: 'LegacyDashboard',
    path: '/dashboard',
    redirect: '/dashboard/workspace',
    meta: {
      hideInBreadcrumb: true,
      hideInMenu: true,
      hideInTab: true,
      title: $t('page.dashboard.workspace'),
    },
  },
];

export default routes;
