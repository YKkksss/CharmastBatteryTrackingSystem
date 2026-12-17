import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'MessageCenter',
    path: '/manage/messages',
    component: () => import('#/views/messages/index.vue'),
    meta: {
      authority: ['admin', 'editor'],
      badgeVariants: 'destructive',
      fullPathKey: false,
      icon: 'lucide:bell',
      order: 43,
      title: $t('page.messages.title'),
    },
  },
] satisfies RouteRecordRaw[];
