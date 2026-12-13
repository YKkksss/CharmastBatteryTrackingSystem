import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

const modelList = () => import('#/views/catalog/models.vue');
const batchList = () => import('#/views/catalog/batches.vue');
const brandPath = '/manage/brands/:brandKey';

const routes: RouteRecordRaw[] = [
  {
    name: 'CatalogModelsHome',
    path: '/manage/models',
    component: modelList,
    meta: {
      authority: ['page.models'],
      fullPathKey: false,
      icon: 'lucide:boxes',
      order: 20,
      title: $t('catalog.modelsMenu'),
    },
  },
  {
    name: 'CatalogProductTemplates',
    path: '/manage/product-templates',
    component: () => import('#/views/catalog/product-templates.vue'),
    meta: {
      authority: ['page.templates'],
      fullPathKey: false,
      icon: 'lucide:file-stack',
      order: 20.5,
      title: $t('content-editor.templateList'),
    },
  },
  {
    name: 'CatalogBatchesHome',
    path: '/manage/batches',
    component: batchList,
    meta: {
      authority: ['page.batches'],
      fullPathKey: false,
      hideInMenu: true,
      icon: 'lucide:layers-3',
      order: 21,
      title: $t('catalog.batches'),
    },
  },
  {
    name: 'CatalogLinksHome',
    path: '/manage/links',
    component: () => import('#/views/catalog/batch-links.vue'),
    meta: {
      authority: ['page.links'],
      fullPathKey: false,
      icon: 'lucide:qr-code',
      order: 22,
      title: $t('qr.title'),
    },
  },
  {
    name: 'CatalogLinks',
    path: `${brandPath}/links`,
    redirect: (to) => ({
      name: 'CatalogLinksHome',
      query: { ...to.query, brand: to.params.brandKey },
      hash: to.hash,
    }),
    meta: {
      authority: ['page.links'],
      hideInMenu: true,
      hideInTab: true,
      title: $t('qr.title'),
    },
  },
  {
    name: 'CatalogQrExport',
    path: '/manage/jobs/:jobId',
    component: () => import('#/views/catalog/qr-export-run.vue'),
    meta: {
      authority: ['page.links', 'page.models'],
      activePath: '/manage/links',
      hideInMenu: true,
      title: $t('qr.runTitle'),
    },
  },
  {
    name: 'CatalogModels',
    path: `${brandPath}/models`,
    redirect: (to) => ({
      name: 'CatalogModelsHome',
      params: {},
      query: {
        ...to.query,
        brand: to.params.brandKey,
      },
      hash: to.hash,
    }),
    meta: {
      authority: ['page.models'],
      activePath: '/manage/models',
      fullPathKey: false,
      hideInMenu: true,
      hideInTab: true,
      title: $t('catalog.models'),
    },
  },
  {
    name: 'CatalogModel',
    path: `${brandPath}/models/:modelId`,
    redirect: (to) => ({
      name: 'CatalogModelsHome',
      params: {},
      query: {
        ...to.query,
        brand: to.params.brandKey,
        model: to.params.modelId,
      },
      hash: to.hash,
    }),
    meta: {
      authority: ['page.models'],
      activePath: '/manage/models',
      fullPathKey: false,
      hideInMenu: true,
      hideInTab: true,
      title: $t('catalog.modelDetail'),
    },
  },
  {
    name: 'CatalogModelScanPreview',
    path: '/manage/models/:brandId/:modelId/scan-preview',
    component: () => import('#/views/catalog/model-scan-preview.vue'),
    meta: {
      authority: ['page.models'],
      hideInMenu: true,
      hideInTab: true,
      noBasicLayout: true,
      title: $t('content-editor.preview'),
    },
  },
  {
    name: 'CatalogBatches',
    path: `${brandPath}/batches`,
    redirect: (to) => ({
      name: 'CatalogBatchesHome',
      query: { ...to.query, brand: to.params.brandKey },
      hash: to.hash,
    }),
    meta: {
      authority: ['page.batches'],
      activePath: '/manage/batches',
      fullPathKey: false,
      hideInMenu: true,
      hideInTab: true,
      title: $t('catalog.batches'),
    },
  },
  {
    name: 'CatalogBatchIntake',
    path: `${brandPath}/batches/intake`,
    component: () => import('#/views/catalog/batch-intake.vue'),
    meta: {
      authority: ['page.batches'],
      activePath: '/manage/batches',
      fullPathKey: false,
      hideInMenu: true,
      title: $t('batch-intake.entry'),
    },
  },
  {
    name: 'CatalogBatch',
    path: `${brandPath}/batches/:batchId`,
    component: () => import('#/views/catalog/batch-detail.vue'),
    meta: {
      authority: ['page.batches'],
      activePath: '/manage/batches',
      fullPathKey: false,
      hideInMenu: true,
      title: $t('catalog.batchDetail'),
    },
  },
  {
    name: 'CatalogBatchPublicationPreview',
    path: `${brandPath}/batches/:batchId/preview`,
    component: () => import('#/views/catalog/batch-publication-preview.vue'),
    meta: {
      authority: ['page.batches'],
      activePath: '/manage/batches',
      fullPathKey: false,
      hideInMenu: true,
      title: $t('publication.preview'),
    },
  },
];

export default routes;
