<script lang="ts" setup>
import type { BatchReview } from '#/api/core/batch-reviews';

import { computed } from 'vue';

import { Tag } from 'ant-design-vue';

import { $t } from '#/locales';

const props = defineProps<{ publication?: boolean; review: BatchReview }>();
const reviewColors = { approved: 'green', pending: 'blue', returned: 'orange' };
const progress = computed(() => {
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
  <Tag v-else :color="reviewColors[review.status]">{{
    $t(`reviews.${review.status}`)
  }}</Tag>
</template>
