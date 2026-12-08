<script lang="ts" setup>
import type { UploadProps } from 'ant-design-vue';

import type {
  ModelQuickImportItem,
  ModelQuickImportPreview,
  ModelQuickImportResult,
  ModelQuickImportResultRow,
  ModelQuickImportSource,
} from '#/api/core/model-quick-import';

import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue';

import { Download, Eye, Inbox, RotateCw, Trash2, Upload } from '@vben/icons';

import { Alert, Button, Modal, Spin, Tag, UploadDragger } from 'ant-design-vue';

import {
  modelQuickImportApi,
  modelQuickImportRowKey,
} from '#/api/core/model-quick-import';
import { getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import { fileIssue } from './model-import-batch';
import ModelQrPreview from './model-qr-preview.vue';

const emit = defineEmits<{ imported: [brandId?: string] }>();

const templateName = '型号快速建档模板.xlsx';
const templateUrl = import.meta.env.BASE_URL + 'templates/' + templateName;
const opened = ref(false);
const files = shallowRef<File[]>([]);
const preview = shallowRef<ModelQuickImportPreview>();
const result = shallowRef<ModelQuickImportResult>();
const qrPreview = useTemplateRef('qrPreview');
const checking = ref(false);
const saving = ref(false);
const failure = ref('');
const retry = ref(0);
const { idempotencyKey, reset } = useCatalogEditor();

const localFileIssues = computed(() => {
  const accepted: File[] = [];
  return files.value.map((file) => {
    const issue = fileIssue(file, accepted);
    if (!issue) accepted.push(file);
    return issue ? $t('model-import.' + issue) : '';
  });
});

const invalid = computed(
  () =>
    preview.value?.files.some((file) => file.error) ||
    preview.value?.items.some((row) => row.errors.length),
);

const selection = computed(() => {
  const items: ModelQuickImportItem[] = [];
  if (!preview.value || invalid.value) return items;
  for (const row of preview.value.items) {
    if (!row.brand_id) continue;
    const source =
      row.row === undefined ? { column: row.column } : { row: row.row };
    items.push({
      ...source,
      filename: row.filename,
      sheet: row.sheet,
      brand_hint: row.brand_hint,
      brand_id: row.brand_id,
      brand_model: row.brand_model,
      generate_qr: row.generate_qr,
    });
  }
  return items;
});

const counts = computed(() => {
  if (!result.value) return undefined;
  const reused = result.value.items.filter((row) => row.reused_model).length;
  return {
    created: result.value.total - reused,
    reused,
    codes: result.value.created_qrs,
    skipped:
      result.value.skipped_duplicates +
      (preview.value?.skipped_duplicates ?? 0),
  };
});

function close() {
  opened.value = false;
  files.value = [];
  result.value = undefined;
}

const dismiss = useDialogDismiss({
  close,
  isBusy: () => saving.value,
  isDirty: () => files.value.length > 0 && !result.value,
});

function open() {
  close();
  opened.value = true;
}

const selectFile: UploadProps['beforeUpload'] = (file) => {
  if (!saving.value) files.value = [...files.value, file];
  return false;
};

function removeFile(index: number) {
  files.value = files.value.filter((_, fileIndex) => fileIndex !== index);
}

watch([files, retry], ([currentFiles], _, onCleanup) => {
  checking.value = false;
  preview.value = undefined;
  failure.value = '';
  reset();
  if (
    !opened.value ||
    !currentFiles.length ||
    localFileIssues.value.some(Boolean)
  )
    return;

  const request = new AbortController();
  checking.value = true;
  const timer = setTimeout(async () => {
    try {
      const checked = await modelQuickImportApi.preview(
        currentFiles,
        request.signal,
      );
      if (!request.signal.aborted) preview.value = checked;
    } catch (error) {
      if (!request.signal.aborted)
        failure.value = getApiMessage(error, $t('model-import.checkFailed'));
    } finally {
      if (!request.signal.aborted) checking.value = false;
    }
  }, 120);
  onCleanup(() => {
    clearTimeout(timer);
    request.abort();
  });
});

async function submit() {
  const items = selection.value;
  if (!items.length || checking.value || saving.value) return;
  failure.value = '';
  saving.value = true;
  try {
    const saved = await modelQuickImportApi.save(items, idempotencyKey(items));
    result.value = saved;
    if (saved.items.length) {
      const brands = new Set(saved.items.map((row) => row.brand_id));
      emit(
        'imported',
        brands.size === 1 ? saved.items[0]?.brand_id : undefined,
      );
    }
  } catch (error) {
    failure.value = getApiMessage(error, $t('model-import.saveFailed'));
  } finally {
    saving.value = false;
  }
}

function sourceLabel({ column, filename, row, sheet }: ModelQuickImportSource) {
  return row === undefined
    ? $t('model-quick-import.sourceColumn', { column, filename, sheet })
    : $t('model-quick-import.sourceRow', { filename, row, sheet });
}

function previewQr(row: ModelQuickImportResultRow) {
  if (!row.qr_id || !row.qr_token || !row.qr_url) return;
  qrPreview.value?.open(row.brand_id, row.model_id, {
    id: row.qr_id,
    token: row.qr_token,
    url: row.qr_url,
  });
}

defineExpose({ open });
</script>

<template>
  <Modal
    :open="opened"
    :title="$t('model-quick-import.title')"
    :body-style="{
      maxHeight: 'min(76dvh, calc(100dvh - 144px))',
      overflowY: 'auto',
    }"
    :closable="!saving"
    :keyboard="!saving"
    :mask-closable="!saving"
    width="min(820px, calc(100vw - 32px))"
    centered
    @cancel="dismiss"
  >
    <div v-if="result && counts" class="grid min-w-0 gap-4 py-3">
      <Alert
        :message="$t('model-quick-import.result', counts)"
        type="success"
        show-icon
      />
      <ul v-if="result.items.length" class="m-0 grid list-none gap-2 p-0">
        <li
          v-for="row in result.items"
          :key="modelQuickImportRowKey(row)"
          class="grid min-w-0 gap-2 rounded-lg border border-border p-3"
        >
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-medium wrap-anywhere">{{ row.brand_model }}</span>
            <Tag :color="row.reused_model ? 'blue' : 'green'" class="m-0">
              {{
                $t(
                  row.reused_model
                    ? 'model-quick-import.reused'
                    : 'model-quick-import.created',
                )
              }}
            </Tag>
            <Tag v-if="row.qr_id" color="green" class="m-0">
              {{ $t('model-quick-import.qrCreated') }}
            </Tag>
          </div>
          <span class="text-xs text-muted-foreground wrap-anywhere">{{
            sourceLabel(row)
          }}</span>
          <div v-if="row.qr_url" class="flex items-start justify-between gap-2">
            <code class="min-w-0 break-all text-xs">{{ row.qr_url }}</code>
            <Button size="small" type="link" @click="previewQr(row)">
              <template #icon
                ><Eye aria-hidden="true" class="size-4"
              /></template>
              {{ $t('content-editor.preview') }}
            </Button>
          </div>
        </li>
      </ul>
    </div>
    <div v-else class="grid min-w-0 gap-4 py-3">
      <div
        class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted/35 p-4"
      >
        <p class="m-0 max-w-lg text-sm text-muted-foreground">
          {{ $t('model-quick-import.templateHelp') }}
        </p>
        <Button :href="templateUrl" :download="templateName">
          <template #icon
            ><Download aria-hidden="true" class="size-4"
          /></template>
          {{ $t('model-quick-import.download') }}
        </Button>
      </div>
      <UploadDragger
        :before-upload="selectFile"
        :disabled="saving"
        :file-list="[]"
        :show-upload-list="false"
        multiple
      >
        <div class="grid place-items-center gap-2 p-4">
          <Inbox aria-hidden="true" class="size-6 text-primary" />
          <span class="text-sm font-medium">{{
            $t('model-import.chooseFiles')
          }}</span>
          <span class="text-xs text-muted-foreground">{{
            $t('model-import.limits')
          }}</span>
        </div>
      </UploadDragger>
      <ul v-if="files.length" class="m-0 grid list-none gap-2 p-0">
        <li
          v-for="(file, index) in files"
          :key="index"
          class="rounded-md bg-muted/50 px-3 py-1.5"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="min-w-0 break-all text-sm">{{ file.name }}</span>
            <Button
              :aria-label="
                $t('model-import.removeFile', { filename: file.name })
              "
              :disabled="saving"
              size="small"
              type="text"
              @click="removeFile(index)"
            >
              <template #icon
                ><Trash2 aria-hidden="true" class="size-4"
              /></template>
            </Button>
          </div>
          <span
            v-if="localFileIssues[index]"
            class="text-xs text-destructive"
            >{{ localFileIssues[index] }}</span
          >
        </li>
      </ul>
      <div
        v-if="checking"
        class="flex items-center gap-2 text-sm"
        role="status"
      >
        <Spin size="small" />{{ $t('model-import.checking') }}
      </div>
      <Alert v-if="failure" :message="failure" type="error" show-icon>
        <template v-if="!preview" #action>
          <Button size="small" @click="retry++">
            <template #icon
              ><RotateCw aria-hidden="true" class="size-4"
            /></template>
            {{ $t('model-import.recheck') }}
          </Button>
        </template>
      </Alert>
      <template v-if="preview">
        <p class="m-0 text-sm font-medium">
          {{
            $t('model-quick-import.summary', {
              count: preview.items.length,
              codes: preview.planned_qr_count,
              skipped: preview.skipped_duplicates,
            })
          }}
        </p>
        <Alert
          v-if="invalid"
          :message="$t('model-quick-import.fixIssues')"
          type="error"
          show-icon
        />
        <Alert
          v-else-if="!selection.length"
          :message="$t('model-quick-import.empty')"
          type="info"
          show-icon
        />
        <template v-for="file in preview.files" :key="file.filename">
          <Alert
            v-if="file.error"
            :message="file.filename"
            :description="file.error"
            type="error"
            show-icon
          />
        </template>
        <ul v-if="preview.items.length" class="m-0 grid list-none gap-2 p-0">
          <li
            v-for="row in preview.items"
            :key="modelQuickImportRowKey(row)"
            class="grid min-w-0 gap-2 rounded-lg border border-border p-3"
          >
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-medium wrap-anywhere"
                >{{ row.brand_name || row.brand_hint }} /
                {{ row.brand_model || '—' }}</span
              >
              <template v-if="!row.errors.length">
                <Tag v-if="row.skipped_duplicate" class="m-0">{{
                  $t('model-quick-import.skipped')
                }}</Tag>
                <template v-else>
                  <Tag
                    :color="row.existing_model_id ? 'blue' : 'green'"
                    class="m-0"
                  >
                    {{
                      $t(
                        row.existing_model_id
                          ? 'model-quick-import.reuse'
                          : 'model-quick-import.create',
                      )
                    }}
                  </Tag>
                  <Tag v-if="row.planned_qr_count" color="green" class="m-0">
                    {{ $t('model-quick-import.planQr') }}
                  </Tag>
                </template>
              </template>
            </div>
            <span class="text-xs text-muted-foreground wrap-anywhere">{{
              sourceLabel(row)
            }}</span>
            <p
              v-for="(error, index) in row.errors"
              :key="index"
              class="m-0 text-xs text-destructive wrap-anywhere"
            >
              {{ error }}
            </p>
          </li>
        </ul>
      </template>
    </div>
    <template #footer>
      <Button v-if="result" type="primary" @click="close">{{
        $t('catalog.closeDetails')
      }}</Button>
      <template v-else>
        <Button :disabled="saving" @click="dismiss">{{
          $t('catalog.cancel')
        }}</Button>
        <Button
          type="primary"
          :disabled="checking || !selection.length"
          :loading="saving"
          @click="submit"
        >
          <template #icon
            ><Upload aria-hidden="true" class="size-4"
          /></template>
          {{ $t('model-quick-import.confirm') }}
        </Button>
      </template>
    </template>
  </Modal>
  <ModelQrPreview ref="qrPreview" />
</template>
