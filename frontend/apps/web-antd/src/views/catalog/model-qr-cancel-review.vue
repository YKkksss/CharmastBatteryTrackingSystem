<script lang="ts" setup>
import type { ModelQr } from '#/api/core/model-qr';

import { ref, shallowRef } from 'vue';

import { Undo2 } from '@vben/icons';
import { Button, message, Modal } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { $t } from '#/locales';

defineProps<{ compact?: boolean; disabled?: boolean; qr: ModelQr }>();
const emit = defineEmits<{ cancelled: [qr: ModelQr]; refresh: [] }>();
const request = shallowRef<ModelQr>();
const saving = ref(false);

async function cancelReview() {
  const qr = request.value;
  if (!qr?.review_id || saving.value) return;
  saving.value = true;
  try {
    const updated = await modelQrApi.cancelReview(qr);
    request.value = undefined;
    message.success($t('model-qr.cancelReviewDone'));
    emit('cancelled', updated);
  } catch (error) {
    message.error(getApiMessage(error, $t('catalog.saveFailed')));
    if ([403, 404, 409, 412].includes(getHttpStatus(error) ?? 0)) {
      request.value = undefined;
      emit('refresh');
    }
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Button
    v-if="qr.review_status === 'pending' && qr.can_cancel_review && qr.review_id"
    :class="compact ? '!p-0' : undefined"
    :disabled="disabled"
    :size="compact ? 'small' : 'middle'"
    :type="compact ? 'link' : 'default'"
    class="cancel-review"
    @click="request = qr"
  >
    <template #icon><Undo2 aria-hidden="true" class="size-4" /></template>
    {{ $t('model-qr.cancelReview') }}
  </Button>
  <Modal
    :open="!!request"
    centered
    :width="460"
    :title="$t('model-qr.cancelReviewTitle')"
    :ok-text="$t('model-qr.cancelReviewConfirm')"
    :cancel-text="$t('catalog.cancel')"
    :confirm-loading="saving"
    :closable="!saving"
    :mask-closable="!saving"
    :keyboard="!saving"
    :cancel-button-props="{ disabled: saving }"
    @cancel="request = undefined"
    @ok="cancelReview"
  >
    <div v-if="request" class="space-y-3 py-3">
      <strong class="block break-all">{{ $t('model-qr.name') }}：{{ request.qr_name }}</strong>
      <p class="leading-6 text-muted-foreground">
        {{ $t(request.published_at ? 'model-qr.cancelReviewPublished' : 'model-qr.cancelReviewDraft') }}
      </p>
    </div>
  </Modal>
</template>

<style scoped>
.cancel-review:not(:disabled) {
  color: #b45309;
}
:global(.dark .cancel-review:not(:disabled)) {
  color: #fbbf24;
}
</style>
