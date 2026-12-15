import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

export default [
  {
    name: 'BrandSeoSettings',
    path: '/manage/brands/:brandKey/templates/seo',
    redirect: (to) => ({
      name: 'BrandManagement',
      query: { seo: to.params.brandKey },
    }),
    meta: {
      authority: ['page.sites'],
      hideInTab: true,
      hideInMenu: true,
      title: $t('brand-seo.title'),
    },
  },
  {
    name: 'SiteBindings',
    path: '/manage/sites',
    redirect: { name: 'BrandManagement', query: { sites: 'overview' } },
    meta: {
      authority: ['page.sites'],
      hideInMenu: true,
      hideInTab: true,
      title: $t('sites.title'),
    },
  },
  {
    name: 'SiteBindingDetail',
    path: '/manage/sites/:domainId',
    redirect: (to) => ({
      name: 'BrandManagement',
      query: { domain: to.params.domainId },
    }),
    meta: {
      authority: ['page.sites'],
      hideInTab: true,
      hideInMenu: true,
      title: $t('sites.detail'),
    },
  },
] satisfies RouteRecordRaw[];
