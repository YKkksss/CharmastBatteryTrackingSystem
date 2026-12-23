<script lang="ts" setup>
import type { ModelQrExportFormat } from '#/api/core/model-qr';

import { ref } from 'vue';

import { Download } from '@vben/icons';

import { Button, Checkbox, CheckboxGroup, Modal } from 'ant-design-vue';

import { modelQrExportFormats } from '#/api/core/model-qr';
import { $t } from '#/locales';

const props = defineProps<{ count: number; loading: boolean }>();
const emit = defineEmits<{ confirm: [formats: ModelQrExportFormat[]] }>();
const open = ref(false);
const formats = ref<ModelQrExportFormat[]>([]);

function show() {
  formats.value = [...modelQrExportFormats];
  open.value = true;
}

function confirm() {
  if (!open.value || props.loading || !formats.value.length) return;
  open.value = false;
  emit('confirm', formats.value);
}
</script>

<template>
  <Button :loading="loading" @click="show">
    <template #icon><Download class="size-4" /></template>
    {{ $t('model-qr.bulkExport') }}
  </Button>
  <Modal
    v-model:open="open"
    centered
    :width="400"
    :z-index="1080"
    :title="$t('model-qr.exportTitle')"
    :ok-text="$t('model-qr.exportConfirm')"
    :ok-button-props="{ disabled: loading || !formats.length }"
    @ok="confirm"
  >
    <div class="pb-2 pt-1 text-sm text-muted-foreground">
      {{ $t('model-qr.exportCount', { count }) }}
    </div>
    <CheckboxGroup
      v-model:value="formats"
      class="!flex w-full flex-col"
      :aria-label="$t('model-qr.exportTitle')"
    >
      <Checkbox
        v-for="format in modelQrExportFormats"
        :key="format"
        :value="format"
        class="!mx-0 !py-2.5"
      >
        {{ $t(`model-qr.exportFormats.${format}`) }}
        <span v-if="format === 'xlsx'" class="ml-1 text-xs text-muted-foreground">
          Excel (.xlsx)
        </span>
      </Checkbox>
    </CheckboxGroup>
  </Modal>
</template>
