<script lang="ts" setup>
import type { TableColumnsType, TableProps, UploadProps } from 'ant-design-vue';

import type {
  ModelImportInput,
  ModelImportIssue,
  ModelImportPreviewRow,
  ModelImportTemplate,
} from '#/api/core/model-import';

import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue';

import { Check, Eye, Inbox, Search, Trash2, X } from '@vben/icons';

import {
  Alert,
  Button,
  Input,
  Modal,
  Select,
  Table,
  UploadDragger,
  message,
} from 'ant-design-vue';

import {
  modelImportApi,
  modelImportConflicts,
  modelImportRowKey,
} from '#/api/core/model-import';
import { contentApi } from '#/api/core/product-content';
import { getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';
import { useCatalogLoad } from './catalog-state';
import ModelImportDetails from './model-import-details.vue';

defineProps<{
  brands: { disabled: boolean; label: string; value: string }[];
}>();
const emit = defineEmits<{ imported: [brandId: string] }>();

const opened = ref(false);
const brandId = ref<string>();
const templateId = ref<string>();
const appliedTemplate = shallowRef<ModelImportTemplate>();
const files = shallowRef<File[]>([]);
const rejected = ref<string[]>([]);
const fileErrors = ref<{ error?: null | string; filename: string }[]>([]);
const rows = ref<ModelImportPreviewRow[]>([]);
const selectedKeys = ref<string[]>([]);
const expandedKeys = ref<string[]>([]);
const previewRequest = shallowRef<AbortController>();
const saving = ref(false);
const error = ref('');
const validationError = ref('');
const validationNonce = ref(0);
const validResult = shallowRef<{
  issues: Map<string, string[]>;
  signature: string;
}>();
const { idempotencyKey, reset } = useCatalogEditor();
const maxFiles = 20;
const maxFileSize = 10 * 1024 * 1024;
const maxTotalSize = 40 * 1024 * 1024;
onScopeDispose(() => previewRequest.value?.abort());

const { data: layout } = useCatalogLoad(
  computed(() => (opened.value ? true : undefined)),
  (_open, signal) => contentApi.layout(signal),
);

const columns = computed<TableColumnsType<ModelImportPreviewRow>>(() => [
  { key: 'source', title: $t('model-import.source'), width: 245 },
  { key: 'factory', title: $t('catalog.factoryModel'), width: 170 },
  { key: 'brand', title: $t('catalog.brandModel'), width: 170 },
  { key: 'details', title: $t('model-import.content'), width: 105 },
  { key: 'issues', title: $t('model-import.issues'), width: 245 },
]);
const rowSelection = computed<
  TableProps<ModelImportPreviewRow>['rowSelection']
>(() => ({
  columnWidth: 42,
  selectedRowKeys: selectedKeys.value,
  getCheckboxProps: () => ({
    disabled: saving.value || Boolean(previewRequest.value),
  }),
  onChange: (keys) => {
    selectedKeys.value = keys.map(String);
  },
}));

const selectedRows = computed(() => {
  const selected = new Set(selectedKeys.value);
  return rows.value.filter((row) => selected.has(modelImportRowKey(row)));
});

function requestItems(): ModelImportInput[] {
  return selectedRows.value.map((row) => ({
    filename: row.filename,
    sheet: row.sheet,
    row: row.row,
    factory_model: row.factory_model.trim(),
    brand_model: row.brand_model.trim(),
    locale: row.locale,
    basic_info: row.basic_info,
    content: row.content,
    ...(row.template_revision_id
      ? { template_revision_id: row.template_revision_id }
      : {}),
  }));
}

const signature = computed(() =>
  JSON.stringify([
    brandId.value,
    templateId.value,
    selectedRows.value.map((row) => [
      modelImportRowKey(row),
      row.factory_model.trim(),
      row.brand_model.trim(),
    ]),
  ]),
);
const checked = computed(
  () => validResult.value?.signature === signature.value,
);
const readyCount = computed(() =>
  checked.value
    ? selectedRows.value.filter(
        (row) => hasValidNames(row) && rowIssues(row).length === 0,
      ).length
    : 0,
);

function hasValidNames(row: ModelImportPreviewRow) {
  return [row.factory_model.trim(), row.brand_model.trim()].every(
    (name) => name.length > 0 && [...name].length <= 120,
  );
}

function rowIssues(row: ModelImportPreviewRow) {
  const source = modelImportRowKey(row);
  if (checked.value && selectedKeys.value.includes(source)) {
    return validResult.value?.issues.get(source) ?? [];
  }
  if (!hasValidNames(row) && !row.errors.length)
    return [$t('model-import.requiredNames')];
  return row.errors;
}

function setIssues(ticket: string, issues: ModelImportIssue[]) {
  validResult.value = {
    signature: ticket,
    issues: new Map(
      issues.map((issue) => [modelImportRowKey(issue), issue.errors]),
    ),
  };
}

watch(
  [signature, validationNonce],
  ([ticket, nonce], [, previousNonce], onCleanup) => {
    if (nonce === previousNonce && validResult.value?.signature === ticket)
      return;
    validResult.value = undefined;
    validationError.value = '';
    error.value = '';
    const brand = brandId.value;
    if (!brand || !selectedRows.value.length) return;

    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const result = await modelImportApi.validate(
          brand,
          requestItems(),
          controller.signal,
        );
        if (!controller.signal.aborted && signature.value === ticket)
          setIssues(ticket, result.items);
      } catch (reason) {
        if (!controller.signal.aborted) {
          validationError.value = getApiMessage(
            reason,
            $t('model-import.checkFailed'),
          );
        }
      }
    }, 500);
    onCleanup(() => {
      clearTimeout(timer);
      controller.abort();
    });
  },
);

const canSave = computed(() =>
  Boolean(
    brandId.value &&
    !previewRequest.value &&
    checked.value &&
    selectedRows.value.length &&
    readyCount.value === selectedRows.value.length &&
    selectedRows.value.every(hasValidNames),
  ),
);

function clearPreview() {
  previewRequest.value?.abort();
  previewRequest.value = undefined;
  rows.value = [];
  appliedTemplate.value = undefined;
  selectedKeys.value = [];
  expandedKeys.value = [];
  fileErrors.value = [];
  validResult.value = undefined;
  validationError.value = '';
  error.value = '';
  reset();
}

function close() {
  opened.value = false;
  files.value = [];
  rejected.value = [];
  templateId.value = undefined;
  clearPreview();
}

const dismiss = useDialogDismiss({
  close,
  isBusy: () => saving.value,
  isDirty: () => files.value.length > 0 || Boolean(templateId.value),
});

function open(initialBrand?: string) {
  close();
  brandId.value = initialBrand;
  opened.value = true;
}

function changeBrand(value: unknown) {
  const brand = typeof value === 'string' ? value : undefined;
  if (brandId.value === brand) return;
  brandId.value = brand;
  templateId.value = undefined;
  clearPreview();
}

function changeTemplate(value: string | undefined) {
  if (templateId.value === value) return;
  templateId.value = value;
  clearPreview();
}

const selectFile: UploadProps['beforeUpload'] = (file) => {
  if (saving.value || previewRequest.value) return false;
  const totalSize = files.value.reduce(
    (total, item) => total + item.size,
    file.size,
  );
  if (
    !file.name.toLowerCase().endsWith('.xlsx') ||
    !file.size ||
    file.size > maxFileSize ||
    files.value.length >= maxFiles ||
    totalSize > maxTotalSize ||
    files.value.some(
      (item) => item.name.toLowerCase() === file.name.toLowerCase(),
    )
  ) {
    rejected.value = [...new Set([...rejected.value, file.name])];
    return false;
  }
  files.value = [...files.value, file];
  rejected.value = rejected.value.filter((name) => name !== file.name);
  clearPreview();
  return false;
};

function rejectFiles(items: File[]) {
  rejected.value = [
    ...new Set([...rejected.value, ...items.map((file) => file.name)]),
  ];
}

function removeFile(filename: string) {
  files.value = files.value.filter((file) => file.name !== filename);
  rejected.value = rejected.value.filter((name) => name !== filename);
  clearPreview();
}

async function preview() {
  const brand = brandId.value;
  if (!brand || !files.value.length || previewRequest.value || saving.value)
    return;
  clearPreview();
  const controller = new AbortController();
  previewRequest.value = controller;
  try {
    const result = await modelImportApi.preview(
      brand,
      files.value,
      controller.signal,
      templateId.value,
    );
    if (controller.signal.aborted) return;
    appliedTemplate.value = result.template;
    fileErrors.value = result.files.filter((file) => file.error);
    rows.value = result.items.map((row) => ({
      ...row,
      factory_model: row.factory_model ?? '',
      brand_model: row.brand_model ?? '',
    }));
    selectedKeys.value = rows.value.map(modelImportRowKey);
    if (rows.value.length) setIssues(signature.value, rows.value);
    if (!rows.value.length && !fileErrors.value.length)
      error.value = $t('model-import.noModels');
  } catch (reason) {
    if (!controller.signal.aborted)
      error.value = getApiMessage(reason, $t('model-import.checkFailed'));
  } finally {
    if (previewRequest.value === controller) previewRequest.value = undefined;
  }
}

function toggleDetails(row: ModelImportPreviewRow) {
  const key = modelImportRowKey(row);
  expandedKeys.value = expandedKeys.value.includes(key)
    ? expandedKeys.value.filter((value) => value !== key)
    : [...expandedKeys.value, key];
}

async function submit() {
  const brand = brandId.value;
  if (!brand || !canSave.value || saving.value) return;
  const ticket = signature.value;
  const items = requestItems();
  saving.value = true;
  error.value = '';
  try {
    const result = await modelImportApi.save(
      brand,
      items,
      idempotencyKey({ brand, items }),
    );
    message.success($t('model-import.success', { count: result.total }));
    close();
    emit('imported', brand);
  } catch (reason) {
    const conflicts = modelImportConflicts(reason);
    if (conflicts) setIssues(ticket, conflicts);
    error.value = getApiMessage(reason, $t('model-import.saveFailed'));
  } finally {
    saving.value = false;
  }
}

defineExpose({ open });
</script>

<template>
  <Modal
    :open="opened"
    :title="$t('model-import.title')"
    width="min(1080px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '70dvh', overflowY: 'auto' }"
    :closable="!saving"
    :keyboard="!saving"
    :mask-closable="!saving"
    centered
    @cancel="dismiss"
  >
    <div class="grid gap-3">
      <p class="m-0 text-sm text-muted-foreground">
        {{ $t('model-import.intro') }}
      </p>
      <div class="flex flex-wrap items-center gap-2">
        <label for="excel-import-brand" class="font-medium">{{
          $t('catalog.brand')
        }}</label>
        <Select
          id="excel-import-brand"
          :aria-label="$t('catalog.brand')"
          :disabled="saving || Boolean(previewRequest)"
          :options="brands"
          :placeholder="$t('model-import.chooseBrand')"
          :value="brandId"
          class="w-48 max-w-full"
          @change="changeBrand"
        />
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <span class="font-medium">{{
          $t('catalog.optionalProductTemplate')
        }}</span>
        <CatalogPicker
          :disabled="!opened || !brandId || saving || Boolean(previewRequest)"
          :label="$t('content-editor.chooseTemplate')"
          :load="
            (query, signal) =>
              contentApi.templateOptions(brandId!, query, signal)
          "
          :scope="brandId ?? ''"
          :value="templateId"
          class="w-60 max-w-full"
          @update:value="changeTemplate"
        />
        <span v-if="templateId" class="text-sm text-muted-foreground">
          {{ $t('model-import.templateMergeHelp') }}
        </span>
      </div>
      <UploadDragger
        accept=".xlsx"
        :before-upload="selectFile"
        :disabled="saving || Boolean(previewRequest)"
        :file-list="[]"
        :show-upload-list="false"
        :height="92"
        multiple
        @dragover.prevent
        @drop.prevent
        @reject="rejectFiles"
      >
        <span class="inline-flex items-center gap-2 font-medium">
          <Inbox aria-hidden="true" class="size-5 text-primary" />
          {{ $t('model-import.chooseFiles') }}
        </span>
        <p class="mt-1 text-sm text-muted-foreground">
          {{ $t('model-import.limits') }}
        </p>
      </UploadDragger>
      <ul
        v-if="files.length"
        class="m-0 grid max-h-28 list-none gap-1 overflow-y-auto p-0 sm:grid-cols-2"
      >
        <li
          v-for="file in files"
          :key="file.name"
          class="flex items-center justify-between gap-2 rounded bg-muted px-2 text-sm"
        >
          <span class="min-w-0 break-all">{{ file.name }}</span>
          <Button
            :aria-label="$t('model-import.removeFile', { filename: file.name })"
            :disabled="saving || Boolean(previewRequest)"
            size="small"
            type="text"
            @click="removeFile(file.name)"
          >
            <template #icon
              ><Trash2 aria-hidden="true" class="size-4"
            /></template>
          </Button>
        </li>
      </ul>
      <Alert
        v-if="rejected.length"
        :message="$t('model-import.rejected')"
        :description="rejected.join(' · ')"
        show-icon
        type="warning"
      />
      <div v-if="rows.length" class="grid gap-1">
        <p class="m-0 text-sm font-medium">
          {{
            $t('model-import.previewSummary', {
              files: files.length,
              models: rows.length,
            })
          }}
        </p>
        <p v-if="appliedTemplate" class="m-0 text-sm text-muted-foreground">
          {{
            $t('model-import.appliedTemplate', {
              name: appliedTemplate.name,
              version: appliedTemplate.version,
            })
          }}
        </p>
        <p class="m-0 text-sm text-muted-foreground">
          {{ $t('model-import.reviewHint') }}
        </p>
      </div>
      <Alert v-if="error" :message="error" show-icon type="error" />
      <Alert
        v-if="validationError"
        :message="validationError"
        show-icon
        type="error"
      >
        <template #action>
          <Button size="small" @click="validationNonce++">
            <template #icon
              ><Search aria-hidden="true" class="size-4"
            /></template>
            {{ $t('model-import.recheck') }}
          </Button>
        </template>
      </Alert>
      <Alert
        v-if="fileErrors.length"
        :message="$t('model-import.fileErrors')"
        show-icon
        type="warning"
      >
        <template #description>
          <ul class="m-0 list-disc ps-4">
            <li
              v-for="file in fileErrors"
              :key="file.filename"
              class="wrap-anywhere"
            >
              {{ file.filename }} · {{ file.error }}
            </li>
          </ul>
        </template>
      </Alert>
      <Table
        v-if="rows.length"
        :columns="columns"
        :data-source="rows"
        :expanded-row-keys="expandedKeys"
        :pagination="
          rows.length > 15 ? { pageSize: 15, showSizeChanger: false } : false
        "
        :row-key="modelImportRowKey"
        :row-selection="rowSelection"
        :scroll="{ x: 980 }"
        :show-expand-column="false"
        class="model-import-table overflow-hidden rounded-lg border border-border"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <div v-if="column.key === 'source'" class="wrap-anywhere text-start">
            <div class="font-medium">{{ record.sheet }}</div>
            <div class="text-xs text-muted-foreground">
              {{
                $t('model-import.sourceFile', {
                  filename: record.filename,
                  row: record.row,
                })
              }}
            </div>
            <div v-if="record.brand_hint" class="text-xs text-muted-foreground">
              {{ $t('model-import.brandHint', { name: record.brand_hint }) }}
            </div>
          </div>
          <Input
            v-else-if="column.key === 'factory'"
            v-model:value="record.factory_model"
            :aria-label="$t('catalog.factoryModel')"
            :disabled="saving"
            :maxlength="120"
          />
          <Input
            v-else-if="column.key === 'brand'"
            v-model:value="record.brand_model"
            :aria-label="$t('catalog.brandModel')"
            :disabled="saving"
            :maxlength="120"
          />
          <Button
            v-else-if="column.key === 'details'"
            type="link"
            size="small"
            :aria-expanded="
              expandedKeys.includes(
                modelImportRowKey(record as ModelImportPreviewRow),
              )
            "
            @click="toggleDetails(record as ModelImportPreviewRow)"
          >
            <template #icon><Eye aria-hidden="true" class="size-4" /></template>
            {{
              $t(
                expandedKeys.includes(
                  modelImportRowKey(record as ModelImportPreviewRow),
                )
                  ? 'model-import.hideContent'
                  : 'model-import.viewContent',
              )
            }}
          </Button>
          <ul
            v-else-if="column.key === 'issues'"
            class="m-0 grid list-none gap-1 p-0 text-start text-xs wrap-anywhere"
          >
            <li
              v-for="(issue, index) in rowIssues(
                record as ModelImportPreviewRow,
              )"
              :key="`error-${index}`"
              class="text-destructive"
            >
              {{ issue }}
            </li>
            <li
              v-for="(warning, index) in record.warnings"
              :key="`warning-${index}`"
              class="text-muted-foreground"
            >
              {{ warning }}
            </li>
          </ul>
        </template>
        <template #expandedRowRender="{ record }">
          <ModelImportDetails :item="record" :layout="layout" />
        </template>
      </Table>
    </div>
    <template #footer>
      <div class="flex flex-wrap items-center justify-end gap-2">
        <span
          v-if="rows.length"
          class="me-auto text-start text-sm text-muted-foreground"
          role="status"
        >
          {{
            checked || !selectedRows.length || validationError
              ? $t('model-import.selected', {
                  count: selectedRows.length,
                  ready: readyCount,
                })
              : $t('model-import.checking')
          }}
        </span>
        <span
          v-else-if="
            brandId &&
            files.length &&
            !previewRequest &&
            !error &&
            !fileErrors.length
          "
          class="me-auto text-start text-sm text-muted-foreground"
        >
          {{ $t('model-import.previewHint') }}
        </span>
        <Button :disabled="saving" @click="dismiss">
          <template #icon><X aria-hidden="true" class="size-4" /></template>
          {{ $t('catalog.cancel') }}
        </Button>
        <Button
          v-if="rows.length"
          type="primary"
          :disabled="!canSave"
          :loading="saving"
          @click="submit"
        >
          <template #icon><Check aria-hidden="true" class="size-4" /></template>
          {{ $t('model-import.confirm') }}
        </Button>
        <Button
          v-else
          type="primary"
          :disabled="!brandId || !files.length"
          :loading="Boolean(previewRequest)"
          @click="preview"
        >
          <template #icon
            ><Search aria-hidden="true" class="size-4"
          /></template>
          {{ $t('model-import.preview') }}
        </Button>
      </div>
    </template>
  </Modal>
</template>

<style scoped>
:deep(.model-import-table .ant-table-tbody > .ant-table-row > td) {
  background: hsl(var(--card));
}

:deep(.model-import-table .ant-table-tbody > .ant-table-row:hover > td),
:deep(
  .model-import-table
    .ant-table-tbody
    > .ant-table-row
    > td.ant-table-cell-row-hover
) {
  background: color-mix(in srgb, hsl(var(--primary)) 6%, hsl(var(--card)));
}
</style>
