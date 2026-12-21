<script lang="ts" setup>
import type { BatchReview } from '#/api/core/batch-reviews';
import type { ModelQrReview } from '#/api/core/model-qr-reviews';
import type { ScanTemplateReview } from '#/api/core/scan-template-reviews';

import { computed } from 'vue';

import { Tag } from 'ant-design-vue';

import { $t } from '#/locales';

import { displayTime } from './catalog-state';

const props = defineProps<{
  publication?: boolean;
  review: BatchReview | ModelQrReview | ScanTemplateReview;
}>();
const reviewColors = { approved: 'green', cancelled: 'default', pending: 'blue', returned: 'orange' };
const progress = computed(() => {
  if (!('confirmation_id' in props.review)) return undefined;
  const { confirmation_id, publication, status } = props.review;
  if (!confirmation_id || status !== 'approved') return undefined;
  const job = publication?.job;
  if (job?.confirmation_id === confirmation_id) {
    if (job.state === 'failed') return ['publicationFailed', 'red'];
    if (job.state === 'superseded') return ['superseded'];
    if (job.state === 'waiting') return ['waitingPublication'];
    if (job.state !== 'verified') return ['publishing', 'blue'];
    return publication?.active?.confirmation_id === confirmation_id
      ? ['published', 'green']
      : ['previouslyPublished'];
  }
  if (publication?.active?.confirmation_id === confirmation_id) {
    return publication.active.verified_at
      ? ['published', 'green']
      : ['publishing', 'blue'];
  }
  return ['waitingPublication'];
});
</script>

<template>
  <template v-if="publication">
    <Tag v-if="progress" :color="progress[1]">{{
      $t(`reviews.${progress[0]}`)
    }}</Tag>
    <span v-else class="text-muted-foreground">—</span>
  </template>
  <template v-else>
    <Tag :color="reviewColors[review.status]">{{ $t(`reviews.${review.status}`) }}</Tag>
    <div v-if="review.status === 'cancelled'" class="mt-1 text-xs text-muted-foreground">
      {{ $t('reviews.cancelledBy') }}: {{ review.decided_name }}
      <div v-if="review.decided_at">{{ displayTime(review.decided_at) }}</div>
    </div>
  </template>
</template>
