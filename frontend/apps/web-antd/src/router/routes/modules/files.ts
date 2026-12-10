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
  {
    name: 'FileLibraryTrash',
    path: '/manage/files/trash',
    component: () => import('#/views/files/index.vue'),
    meta: {
      authority: ['page.files'],
      hideInMenu: true,
      title: $t('files.trash'),
    },
  },
  {
    name: 'FileLibraryDetail',
    path: '/manage/files/:fileId',
    component: () => import('#/views/files/detail.vue'),
    meta: {
      authority: ['page.files'],
      hideInMenu: true,
      title: $t('files.details'),
    },
  },
] satisfies RouteRecordRaw[];
