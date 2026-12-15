import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'ManagementRequests',
    path: '/manage/admin-change-requests',
    redirect: { name: 'BatchReviews', query: { section: 'management' } },
    meta: {
      authority: ['admin', 'editor'],
      hideInMenu: true,
      hideInTab: true,
      title: $t('management-requests.title'),
    },
  },
  {
    name: 'ManagementRequestDetail',
    path: '/manage/admin-change-requests/:requestId',
    component: () => import('#/views/management-requests/detail.vue'),
    meta: {
      activePath: '/manage/reviews',
      authority: ['admin', 'editor'],
      hideInMenu: true,
      title: $t('management-requests.detail'),
    },
  },
] satisfies RouteRecordRaw[];
