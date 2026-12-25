<script lang="ts" setup>
import { ref } from 'vue';

import { Download, Inbox, Trash2 } from '@vben/icons';
import { Alert, Button, Modal, UploadDragger, message } from 'ant-design-vue';
import type { UploadProps } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { getApiMessage } from '#/api/request';
import { useCatalogEditor } from './catalog-editor-state';
import { $t } from '#/locales';

const props = defineProps<{ brandId: string; modelId: string }>();
const emit = defineEmits<{ created: [count: number] }>();
const opened = ref(false);
const file = ref<File>();
const saving = ref(false);
const error = ref('');
const { idempotencyKey, reset } = useCatalogEditor();
const templateName = '二维码批量创建模板.xlsx';

function close() {
  if (saving.value) return;
  opened.value = false;
  file.value = undefined;
  error.value = '';
  reset();
}

function open() {
  close();
  opened.value = true;
}

const selectFile: UploadProps['beforeUpload'] = (next) => {
  if (!saving.value) {
    file.value = next;
    error.value = '';
  }
  return false;
};

async function submit() {
  if (!file.value || saving.value) return;
  saving.value = true;
  error.value = '';
  try {
    const result = await modelQrApi.bulkCreate(
      props.brandId,
      props.modelId,
      idempotencyKey({ name: file.value.name, size: file.value.size, lastModified: file.value.lastModified }),
      file.value,
    );
    message.success($t('model-qr.bulkCreateSuccess', { count: result.total }));
    emit('created', result.total);
    close();
  } catch (reason) {
    error.value = getApiMessage(reason, $t('model-qr.bulkCreateFailed'));
  } finally {
    saving.value = false;
  }
}

defineExpose({ open });
</script>

<template>
  <Modal
    :open="opened"
    :title="$t('model-qr.bulkCreateTitle')"
    :confirm-loading="saving"
    :closable="!saving"
    :keyboard="!saving"
    :mask-closable="!saving"
    centered
    width="min(680px, calc(100vw - 2rem))"
    :ok-text="$t('model-qr.bulkCreateConfirm')"
    :ok-button-props="{ disabled: !file }"
    @cancel="close"
    @ok="submit"
  >
    <div class="grid gap-5 py-3 sm:gap-6 sm:py-4">
      <section class="grid gap-3 rounded-xl border border-border bg-muted/30 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-5 sm:p-5">
        <div class="flex min-w-0 items-start gap-3">
          <div class="grid size-10 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
            <Download aria-hidden="true" class="size-5" />
          </div>
          <div class="min-w-0">
            <h3 class="m-0 text-base font-semibold">{{ $t('model-qr.bulkTemplateTitle') }}</h3>
            <p class="mb-0 mt-1.5 text-sm leading-6 text-muted-foreground">{{ $t('model-qr.bulkTemplateHelp') }}</p>
          </div>
        </div>
        <Button class="w-full sm:w-auto" :href="modelQrApi.bulkTemplate(brandId, modelId)" :download="templateName">
          <template #icon><Download aria-hidden="true" class="size-4" /></template>
          {{ $t('model-qr.bulkTemplateDownload') }}
        </Button>
      </section>
      <section class="grid gap-3">
        <div>
          <h3 class="m-0 text-base font-semibold">{{ $t('model-qr.bulkUploadTitle') }}</h3>
          <p class="mb-0 mt-1.5 text-sm leading-6 text-muted-foreground">{{ $t('model-qr.bulkUploadHelp') }}</p>
        </div>
        <UploadDragger :before-upload="selectFile" :disabled="saving" :file-list="[]" :show-upload-list="false" accept=".xlsx">
          <div class="flex min-h-36 flex-col items-center justify-center gap-2.5 p-4 sm:min-h-40 sm:p-5">
            <div class="grid size-10 place-items-center rounded-lg bg-primary/10 text-primary"><Inbox aria-hidden="true" class="size-6" /></div>
            <span class="text-sm font-medium">{{ $t('model-qr.bulkChooseFile') }}</span>
            <span class="text-xs text-muted-foreground">{{ $t('model-qr.bulkFileLimit') }}</span>
          </div>
        </UploadDragger>
        <div v-if="file" class="flex items-center justify-between gap-2 rounded-md bg-muted/50 px-3 py-2 text-sm">
          <span class="min-w-0 break-all">{{ file.name }}</span>
          <Button type="text" size="small" :disabled="saving" :aria-label="$t('model-qr.bulkRemoveFile')" @click="file = undefined">
            <template #icon><Trash2 aria-hidden="true" class="size-4" /></template>
          </Button>
        </div>
        <Alert v-if="error" :message="error" show-icon type="error" />
      </section>
    </div>
  </Modal>
</template>
