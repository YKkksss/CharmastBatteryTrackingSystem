import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

const auditPath = '/manage/team/audit';
const AuditPage = () => import('#/views/audit/index.vue');

export default [
  {
    name: 'AuditEvents',
    path: auditPath,
    component: AuditPage,
    meta: {
      authority: ['page.audit'],
      icon: 'lucide:history',
      order: 60,
      title: $t('audit.title'),
    },
  },
  {
    name: 'AuditEvent',
    path: `${auditPath}/:eventId`,
    component: AuditPage,
    meta: {
      authority: ['page.audit'],
      activePath: auditPath,
      fullPathKey: false,
      hideInMenu: true,
      title: $t('audit.details'),
    },
  },
] satisfies RouteRecordRaw[];
