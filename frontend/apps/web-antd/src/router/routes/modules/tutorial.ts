import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'UsageTutorial',
    path: '/manage/help',
    component: () => import('#/views/tutorial/index.vue'),
    meta: {
      fullPathKey: false,
      icon: 'lucide:book-open',
      order: 61,
      title: $t('tutorial.title'),
    },
  },
] satisfies RouteRecordRaw[];
