import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

const routes: RouteRecordRaw[] = [
  {
    name: 'CatalogAnalyticsHome',
    path: '/manage/analytics',
    component: () => import('#/views/analytics/index.vue'),
    meta: {
      authority: ['admin', 'editor'],
      fullPathKey: false,
      icon: 'lucide:chart-no-axes-combined',
      order: 61,
      title: $t('analytics.title'),
    },
  },
  {
    name: 'CatalogAnalytics',
    path: '/manage/brands/:brandKey/analytics',
    redirect: (to) => ({
      name: 'CatalogAnalyticsHome',
      query: { ...to.query, brand: to.params.brandKey },
      hash: to.hash,
    }),
    meta: {
      authority: ['admin', 'editor'],
      hideInMenu: true,
      hideInTab: true,
      title: $t('analytics.title'),
    },
  },
];

export default routes;
