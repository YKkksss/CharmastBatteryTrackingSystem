import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'FileLibrary',
    path: '/manage/files',
    component: () => import('#/views/files/index.vue'),
    meta: {
      authority: ['page.files'],
      icon: 'lucide:folder-open',
      order: 42,
      title: $t('files.menu'),
    },
  },
] satisfies RouteRecordRaw[];
