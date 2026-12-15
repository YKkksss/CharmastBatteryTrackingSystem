<script lang="ts" setup>
import type { ModelQr } from '#/api/core/model-qr';

import { ref } from 'vue';

import { Trash2 } from '@vben/icons';

import { Alert, Button, Input, Modal } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';

const { administrator, allows } = useStaffPermissions();
const props = defineProps<{
  brandId: string;
  compact?: boolean;
  disabled?: boolean;
  modelId: string;
  qr: ModelQr;
}>();
const emit = defineEmits<{ requested: [ModelQr]; refresh: [] }>();
const { error, persist, reset, saving, stale } = useCatalogEditor();
const open = ref(false);
const reason = ref('');

function show() {
  reason.value = '';
  reset();
  open.value = true;
}

async function submit() {
  if (!reason.value.trim() || props.disabled) return;
  await persist(
    () =>
      modelQrApi.requestWithdrawal(
        props.brandId,
        props.modelId,
        props.qr,
        reason.value.trim(),
      ),
    (qr) => {
      open.value = false;
      emit('requested', qr);
    },
  );
}
</script>

<template>
  <Button
    v-if="qr.withdrawal_can_request && allows('model.qr.submit')"
    :class="compact ? '!p-0' : undefined"
    :disabled="disabled"
    :size="compact ? 'small' : 'middle'"
    :type="compact ? 'link' : 'default'"
    danger
    @click="show"
  >
    <template #icon><Trash2 aria-hidden="true" class="size-4" /></template>
    {{ $t('model-qr.requestWithdrawal') }}
  </Button>
  <Modal
    v-model:open="open"
    :title="$t('model-qr.requestWithdrawal')"
    :ok-text="$t(administrator ? 'reviews.apply' : 'management-requests.submit')"
    :cancel-text="$t('catalog.cancel')"
    :confirm-loading="saving"
    :ok-button-props="{
      disabled: !reason.trim() || stale || disabled,
      danger: true,
    }"
    :cancel-button-props="{ disabled: saving }"
    :closable="!saving"
    :mask-closable="!saving"
    :keyboard="!saving"
    @ok="submit"
  >
    <div class="space-y-3 py-2">
      <p class="break-all text-muted-foreground">{{ qr.url }}</p>
      <p>{{ $t('model-qr.withdrawalNotice') }}</p>
      <Alert v-if="error" :message="error" type="error" show-icon />
      <Button
        v-if="stale"
        @click="
          open = false;
          emit('refresh');
        "
      >
        {{ $t('catalog.reload') }}
      </Button>
      <Input.TextArea
        v-model:value="reason"
        :aria-label="$t('model-qr.withdrawalReason')"
        :placeholder="$t('model-qr.withdrawalReason')"
        :maxlength="500"
        :rows="3"
        show-count
      />
    </div>
  </Modal>
</template>
