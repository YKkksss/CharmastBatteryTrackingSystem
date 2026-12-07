import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';
import { NO_PAGE_ACCESS_PATH } from '#/router/page-access';

export default [
  {
    name: 'NoPageAccess',
    path: NO_PAGE_ACCESS_PATH,
    component: () => import('#/views/_core/fallback/no-page-access.vue'),
    meta: {
      hideInBreadcrumb: true,
      hideInMenu: true,
      hideInTab: true,
      title: $t('ui.fallback.forbidden'),
    },
  },
] satisfies RouteRecordRaw[];
