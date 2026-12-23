import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'PlatformSettings',
    path: '/manage/settings',
    component: () => import('#/views/settings/index.vue'),
    meta: {
      authority: ['page.settings'],
      icon: 'lucide:settings',
      order: 61.5,
      title: '系统设置',
    },
  },
  {
    name: 'TeamMembers',
    path: '/manage/team/members',
    component: () => import('#/views/members/index.vue'),
    meta: {
      authority: ['page.members'],
      icon: 'lucide:users-round',
      order: 59,
      title: $t('page.team.membersAndRoles'),
    },
  },
] satisfies RouteRecordRaw[];
