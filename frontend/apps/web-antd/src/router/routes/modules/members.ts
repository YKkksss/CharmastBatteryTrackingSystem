import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'TeamMembers',
    path: '/manage/team/members',
    component: () => import('#/views/members/index.vue'),
    meta: {
      authority: ['admin'],
      icon: 'lucide:users-round',
      order: 59,
      title: $t('page.team.membersAndRoles'),
    },
  },
] satisfies RouteRecordRaw[];
