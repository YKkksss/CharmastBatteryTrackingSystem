import type { RouteRecordRaw } from 'vue-router';

import { $t } from '#/locales';

const path = '/manage/reviews';
const authority = ['page.reviews'];

export default [
  {
    name: 'BatchReviews',
    path,
    alias: '/manage/brands/:brandKey?/reviews',
    component: () => import('#/views/catalog/batch-reviews.vue'),
    meta: {
      authority,
      fullPathKey: false,
      icon: 'lucide:clipboard-check',
      order: 21.5,
      title: $t('reviews.title'),
    },
  },
  {
    name: 'BatchReview',
    path: `${path}/:reviewId`,
    alias: '/manage/brands/:brandKey?/reviews/:reviewId',
    component: () => import('#/views/catalog/batch-review-detail.vue'),
    meta: {
      activePath: path,
      authority,
      hideInMenu: true,
      title: $t('reviews.detail'),
    },
  },
] satisfies RouteRecordRaw[];
