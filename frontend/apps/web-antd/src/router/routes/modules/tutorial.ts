import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'UsageTutorial',
    path: '/manage/help',
    component: () => import('#/views/tutorial/index.vue'),
    meta: {
      authority: ['page.tutorial'],
      fullPathKey: false,
      icon: 'lucide:book-open',
      link: '/help',
      openInNewWindow: true,
      order: 62,
      title: $t('tutorial.title'),
    },
  },
] satisfies RouteRecordRaw[];
