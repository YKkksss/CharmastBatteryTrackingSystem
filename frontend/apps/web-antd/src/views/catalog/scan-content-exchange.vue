<script lang="ts" setup>
import type {
  ModelQrImportPreview,
  ScanContentFormat,
} from '#/api/core/model-qr';

import { onScopeDispose, ref, shallowRef, useTemplateRef } from 'vue';

import { ArrowRightLeft } from '@vben/icons';

import { Alert, Button, Modal, Space } from 'ant-design-vue';
import { modelQrApi } from '#/api/core/model-qr';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { saveCsv } from './batch-intake-format';

const props = defineProps<{
  brandId: string;
  changed: boolean;
  importDisabled: boolean;
  modelId: string;
  qrId: string;
}>();
const emit = defineEmits<{ imported: [draft: ModelQrImportPreview] }>();
const open = ref(false);
const busy = ref(false);
const error = ref('');
const name = ref('');
const draft = shallowRef<ModelQrImportPreview>();
const upload = useTemplateRef('upload');
let controller: AbortController | undefined;

function reset() {
  controller?.abort();
  controller = undefined;
  busy.value = false;
  draft.value = undefined;
  error.value = '';
  name.value = '';
}

function close() {
  open.value = false;
  reset();
}

onScopeDispose(reset);

async function download(format: ScanContentFormat) {
  busy.value = true;
  error.value = '';
  try {
    const file = await modelQrApi.exportContent(
      props.brandId,
      props.modelId,
      props.qrId,
      format,
    );
    saveCsv(`scan-page-${props.qrId}.${format}`, file);
  } catch (reason) {
    error.value = getApiMessage(reason, $t('scan-template.exchangeFailed'));
  } finally {
    busy.value = false;
  }
}

async function precheck(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file || props.importDisabled || busy.value) return;
  const format = file.name.split('.').at(-1)?.toLowerCase();
  if (format !== 'csv' && format !== 'xlsx') return;
  reset();
  const request = new AbortController();
  controller = request;
  name.value = file.name;
  busy.value = true;
  try {
    draft.value = await modelQrApi.importContent(
      props.brandId,
      props.modelId,
      props.qrId,
      format,
      file,
      request.signal,
    );
  } catch (reason) {
    if (!request.signal.aborted)
      error.value = getApiMessage(reason, $t('scan-template.exchangeFailed'));
  } finally {
    if (controller === request) busy.value = false;
  }
}

function apply() {
  if (!draft.value || props.importDisabled) return;
  emit('imported', draft.value);
  close();
}
</script>

<template>
  <Button style="--tool-color: var(--exchange)" @click="open = true">
    <template #icon><ArrowRightLeft aria-hidden="true" class="size-4" /></template>
    {{ $t('scan-template.exchange') }}
  </Button>
  <Modal
    :open="open"
    :title="$t('scan-template.exchange')"
    :footer="null"
    @cancel="close"
  >
    <div class="dialog-form-section grid gap-3">
      <p class="mb-0">{{ $t('scan-template.exchangeHint') }}</p>
      <Alert
        v-if="changed"
        :message="$t('scan-template.exchangeSavedOnly')"
        type="info"
        show-icon
      />
      <Space wrap>
        <Button :disabled="busy" @click="download('csv')">{{
          $t('scan-template.exportCsv')
        }}</Button>
        <Button :disabled="busy" @click="download('xlsx')">{{
          $t('scan-template.exportXlsx')
        }}</Button>
        <Button :disabled="importDisabled || busy" @click="upload?.click()">
          {{ $t('scan-template.selectContentFile') }}
        </Button>
        <input
          ref="upload"
          type="file"
          accept=".csv,.xlsx"
          hidden
          @change="precheck"
        />
      </Space>
      <Alert v-if="error" :message="error" type="error" show-icon />
      <Alert
        v-if="draft"
        :message="name"
        :description="$t('scan-template.importContentHint')"
        type="warning"
        show-icon
      />
      <div class="flex justify-end gap-2">
        <Button @click="close">{{ $t('catalog.cancel') }}</Button>
        <Button
          v-if="draft"
          type="primary"
          :disabled="importDisabled"
          @click="apply"
        >
          {{ $t('scan-template.applyImportedContent') }}
        </Button>
      </div>
    </div>
  </Modal>
</template>
