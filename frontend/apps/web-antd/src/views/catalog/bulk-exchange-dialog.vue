<script setup lang="ts">
import type { TableColumnsType, UploadProps } from 'ant-design-vue';

import type {
  BulkDataset,
  BulkExchangeRun,
  BulkExportDataset,
  BulkExportSelection,
  BulkFormat,
  BulkWriteMode,
} from '#/api/core/bulk-exchange';

import { computed, ref, shallowRef, watch } from 'vue';

import { Download, Inbox, RotateCw, X } from '@vben/icons';

import {
  Alert,
  Button,
  DatePicker,
  Modal,
  Select,
  Table,
  TabPane,
  Tabs,
  Tag,
  UploadDragger,
} from 'ant-design-vue';

import { bulkExchangeApi } from '#/api/core/bulk-exchange';
import { catalogApi } from '#/api/core/catalog';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { saveCsv } from './batch-intake-format';
import BulkExchangeRunDetails from './bulk-exchange-run.vue';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPagination from './catalog-pagination.vue';
import CatalogPicker from './catalog-picker.vue';
import { displayTime, useCatalogLoad } from './catalog-state';
import { modelLabel } from './model-label';

const props = defineProps<{
  brandId?: string | undefined;
  brandOptions: { label: string; value: string }[];
  canImport: boolean;
}>();
const emit = defineEmits<{ imported: [] }>();
const opened = ref(false);
const activeTab = ref('import');
const importDataset = ref<BulkDataset>('products');
const importFormat = ref<BulkFormat>('xlsx');
const mode = ref<BulkWriteMode>('create_drafts');
const file = shallowRef<File>();
const fileError = ref('');
const downloadingTemplate = ref<'example' | 'template'>();
const templateError = ref('');
const exportDataset = ref<BulkExportDataset>('full');
const exportFormat = ref<BulkFormat>('xlsx');
const exportBrand = ref<string>();
const exportModel = ref<string>();
const month = ref<string>();
const exportStatus = ref<string>();
const runId = ref<string>();
const page = ref(1);
const size = ref(20);
const action = useCatalogEditor();
const runsKey = computed(() =>
  opened.value && activeTab.value === 'runs' && !runId.value
    ? ([page.value, size.value] as const)
    : undefined,
);
const runs = useCatalogLoad(runsKey, ([current, pageSize], signal) =>
  bulkExchangeApi.list(current, pageSize, signal),
);
const importDatasets = computed(() =>
  (['products', 'batches', 'full'] as const).map((value) => ({
    label: $t('bulk-exchange.dataset.' + value),
    value,
  })),
);
const exportDatasets = computed(() => [
  ...importDatasets.value,
  { label: $t('bulk-exchange.dataset.links'), value: 'links' },
]);
const formats = [
  { label: 'CSV', value: 'csv' },
  { label: 'XLSX', value: 'xlsx' },
];
const modes = computed(() =>
  (['create_drafts', 'update_drafts'] as const).map((value) => ({
    label: $t('bulk-exchange.mode.' + value),
    value,
  })),
);
const statuses = computed(() => {
  const values =
    exportDataset.value === 'products'
      ? ['active', 'archived']
      : ['active', 'archived', 'draft', 'published'];
  return values.map((value) => ({
    label: $t('bulk-exchange.filter.' + value),
    value,
  }));
});
const columns = computed<TableColumnsType<BulkExchangeRun>>(() => [
  { title: $t('bulk-exchange.task'), key: 'task', width: 180 },
  { title: $t('bulk-exchange.status'), key: 'status', width: 130 },
  { title: $t('bulk-exchange.progress'), key: 'progress', width: 110 },
  { title: $t('bulk-exchange.created'), key: 'created', width: 160 },
  { title: $t('catalog.operations'), key: 'actions', width: 100 },
]);
const extension = computed(() =>
  importDataset.value === 'full' && importFormat.value === 'csv'
    ? 'zip'
    : importFormat.value,
);
let importKey = '';

watch([importDataset, importFormat], () => {
  clearFile();
  templateError.value = '';
});
watch(mode, () => {
  importKey = '';
  action.reset();
});
watch(exportBrand, () => (exportModel.value = undefined));
watch(exportDataset, (dataset) => {
  if (dataset === 'products') month.value = undefined;
  exportStatus.value = undefined;
});

function open() {
  page.value = 1;
  exportBrand.value = props.brandId;
  activeTab.value = props.canImport ? 'import' : 'export';
  opened.value = true;
}

function close(force = false) {
  if (!force && action.saving.value) return;
  opened.value = false;
  runId.value = undefined;
  clearFile();
}

defineExpose({ close: () => close(true), open });

function clearFile() {
  file.value = undefined;
  fileError.value = '';
  importKey = '';
  action.reset();
}

const selectFile: UploadProps['beforeUpload'] = (selected) => {
  clearFile();
  if (!selected.name.toLowerCase().endsWith('.' + extension.value)) {
    fileError.value = $t('bulk-exchange.badExtension', {
      extension: extension.value.toUpperCase(),
    });
  } else if (!selected.size || selected.size > 32 * 1024 * 1024) {
    fileError.value = $t('bulk-exchange.badFileSize');
  } else {
    file.value = selected;
  }
  return false;
};

function showRun(run: BulkExchangeRun) {
  activeTab.value = 'runs';
  runId.value = run.id;
  action.reset();
}

async function downloadTemplate(example: boolean) {
  if (downloadingTemplate.value) return;
  const dataset = importDataset.value;
  const format = importFormat.value;
  const suffix = extension.value;
  downloadingTemplate.value = example ? 'example' : 'template';
  templateError.value = '';
  try {
    const blob = await bulkExchangeApi.template(dataset, format, example);
    saveCsv(dataset + '-' + downloadingTemplate.value + '.' + suffix, blob);
  } catch (reason) {
    templateError.value = getApiMessage(
      reason,
      $t('bulk-exchange.downloadFailed'),
    );
  } finally {
    downloadingTemplate.value = undefined;
  }
}

async function startImport() {
  const selected = file.value;
  if (!selected || !props.canImport) return;
  importKey ||= crypto.randomUUID();
  await action.persist(
    () =>
      bulkExchangeApi.createImport(
        importDataset.value,
        importFormat.value,
        mode.value,
        selected,
        importKey,
      ),
    (run) => {
      if (!opened.value) return;
      clearFile();
      showRun(run);
    },
  );
}

async function startExport() {
  const selection: BulkExportSelection = {
    brand_id: exportBrand.value || undefined,
    dataset: exportDataset.value,
    format: exportFormat.value,
    manufacture_month: month.value || undefined,
    model_id: exportModel.value || undefined,
    status: exportStatus.value || undefined,
  };
  await action.persist(
    () =>
      bulkExchangeApi.createExport(selection, action.idempotencyKey(selection)),
    (run) => {
      if (opened.value) showRun(run);
    },
  );
}

async function loadModels(search: string, signal: AbortSignal) {
  const params = { page: 1, page_size: 20, q: search || undefined };
  const data = await (exportBrand.value
    ? catalogApi.models(exportBrand.value, params, signal)
    : catalogApi.allModels(params, signal));
  return data.items.map((item) => ({
    label: exportBrand.value
      ? modelLabel(item.brand_model, item.factory_model)
      : `${item.brand_name} · ${modelLabel(item.brand_model, item.factory_model)}`,
    value: item.id,
  }));
}
</script>

<template>
  <Modal
    :open="opened"
    :title="$t('bulk-exchange.title')"
    :width="940"
    :closable="!action.saving.value"
    :keyboard="!action.saving.value"
    :mask-closable="false"
    centered
    @cancel="close()"
  >
    <div class="max-h-[70vh] min-w-0 overflow-y-auto px-1">
      <BulkExchangeRunDetails
        v-if="runId"
        :key="runId"
        :run-id="runId"
        @back="runId = undefined"
        @imported="emit('imported')"
      />
      <Tabs v-else v-model:active-key="activeTab" @change="action.reset()">
        <TabPane
          v-if="canImport"
          key="import"
          :tab="$t('bulk-exchange.importTab')"
        >
          <div class="grid gap-4 pb-3">
            <Alert
              :message="$t('bulk-exchange.importHelp')"
              type="info"
              show-icon
            />
            <div class="grid gap-3 sm:grid-cols-3">
              <label class="grid gap-1">
                <span>{{ $t('bulk-exchange.datasetLabel') }}</span>
                <Select
                  v-model:value="importDataset"
                  :aria-label="$t('bulk-exchange.datasetLabel')"
                  :options="importDatasets"
                  :disabled="action.saving.value"
                />
              </label>
              <label class="grid gap-1">
                <span>{{ $t('bulk-exchange.format') }}</span>
                <Select
                  v-model:value="importFormat"
                  :aria-label="$t('bulk-exchange.format')"
                  :options="formats"
                  :disabled="action.saving.value"
                />
              </label>
              <label class="grid gap-1">
                <span>{{ $t('bulk-exchange.modeLabel') }}</span>
                <Select
                  v-model:value="mode"
                  :aria-label="$t('bulk-exchange.modeLabel')"
                  :options="modes"
                  :disabled="action.saving.value"
                />
              </label>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <Button
                :loading="downloadingTemplate === 'template'"
                @click="downloadTemplate(false)"
              >
                <template #icon>
<Download aria-hidden="true" class="size-4" />
</template>
                {{ $t('bulk-exchange.downloadTemplate') }}
              </Button>
              <Button
                :loading="downloadingTemplate === 'example'"
                @click="downloadTemplate(true)"
              >
                {{ $t('bulk-exchange.downloadExample') }}
              </Button>
            </div>
            <UploadDragger
              :accept="`.${ extension}`"
              :before-upload="selectFile"
              :disabled="action.saving.value"
              :file-list="[]"
              :show-upload-list="false"
            >
              <div class="grid place-items-center gap-2 p-4">
                <Inbox aria-hidden="true" class="size-6 text-primary" />
                <span class="text-sm font-medium">{{
                  $t('bulk-exchange.chooseFile')
                }}</span>
                <span class="text-xs text-muted-foreground">{{
                  $t('bulk-exchange.fileHelp', {
                    extension: extension.toUpperCase(),
                  })
                }}</span>
              </div>
            </UploadDragger>
            <div
              v-if="file"
              class="flex min-w-0 items-center justify-between gap-2 rounded-md bg-muted/50 px-3 py-2"
            >
              <span class="min-w-0 break-all">{{ file.name }}</span>
              <Button
                type="text"
                size="small"
                :aria-label="$t('bulk-exchange.removeFile')"
                :disabled="action.saving.value"
                @click="clearFile"
              >
                <template #icon>
<X aria-hidden="true" class="size-4" />
</template>
              </Button>
            </div>
            <Alert
              v-if="fileError || templateError || action.error.value"
              :message="fileError || templateError || action.error.value"
              type="error"
              show-icon
            />
          </div>
        </TabPane>
        <TabPane key="export" :tab="$t('bulk-exchange.exportTab')">
          <div class="grid gap-4 pb-3">
            <Alert
              :message="$t('bulk-exchange.exportHelp')"
              type="info"
              show-icon
            />
            <div class="grid gap-3 sm:grid-cols-2">
              <label class="grid gap-1">
                <span>{{ $t('bulk-exchange.datasetLabel') }}</span>
                <Select
                  v-model:value="exportDataset"
                  :aria-label="$t('bulk-exchange.datasetLabel')"
                  :options="exportDatasets"
                  :disabled="action.saving.value"
                />
              </label>
              <label class="grid gap-1">
                <span>{{ $t('bulk-exchange.format') }}</span>
                <Select
                  v-model:value="exportFormat"
                  :aria-label="$t('bulk-exchange.format')"
                  :options="formats"
                  :disabled="action.saving.value"
                />
              </label>
              <label class="grid gap-1">
                <span>{{ $t('catalog.brand') }}</span>
                <Select
                  v-model:value="exportBrand"
                  :aria-label="$t('catalog.brand')"
                  :options="brandOptions"
                  :placeholder="$t('catalog.allBrands')"
                  :disabled="action.saving.value"
                  option-filter-prop="label"
                  show-search
                  allow-clear
                />
              </label>
              <label class="grid gap-1">
                <span>{{ $t('catalog.model') }}</span>
                <CatalogPicker
                  v-model:value="exportModel"
                  :label="$t('catalog.model')"
                  :load="loadModels"
                  :dropdown-match-select-width="false"
                  :scope="exportBrand ?? 'all'"
                  :disabled="action.saving.value"
                />
              </label>
              <label v-if="exportDataset !== 'products'" class="grid gap-1">
                <span>{{ $t('catalog.batchMonth') }}</span>
                <DatePicker
                  v-model:value="month"
                  :aria-label="$t('catalog.batchMonth')"
                  :disabled="action.saving.value"
                  format="YYYY-MM"
                  picker="month"
                  value-format="YYYY-MM"
                />
              </label>
              <label class="grid gap-1">
                <span>{{ $t('bulk-exchange.status') }}</span>
                <Select
                  v-model:value="exportStatus"
                  :aria-label="$t('bulk-exchange.status')"
                  :options="statuses"
                  :placeholder="$t('bulk-exchange.allStatuses')"
                  :disabled="action.saving.value"
                  allow-clear
                />
              </label>
            </div>
            <Alert
              v-if="action.error.value"
              :message="action.error.value"
              type="error"
              show-icon
            />
          </div>
        </TabPane>
        <TabPane key="runs" :tab="$t('bulk-exchange.runsTab')">
          <div class="grid gap-3 pb-3">
            <div class="flex justify-end">
              <Button :loading="runs.loading.value" @click="runs.reload">
                <template #icon>
<RotateCw aria-hidden="true" class="size-4" />
</template>
                {{ $t('catalog.reload') }}
              </Button>
            </div>
            <Alert
              v-if="runs.error.value"
              :message="runs.error.value"
              type="error"
              show-icon
            />
            <div
              class="overflow-hidden rounded-lg border border-border bg-card"
            >
              <Table
                row-key="id"
                :columns="columns"
                :data-source="runs.data.value?.items ?? []"
                :loading="runs.loading.value"
                :pagination="false"
                :scroll="{ x: 680 }"
                size="small"
              >
                <template #bodyCell="{ column, record }">
                  <span v-if="column.key === 'task'">{{ $t(`bulk-exchange.operation.${ record.operation}`) }} ·
                    {{ $t(`bulk-exchange.dataset.${ record.dataset}`) }}</span>
                  <Tag v-else-if="column.key === 'status'">
{{
                    $t(`bulk-exchange.state.${ record.status}`)
                  }}
</Tag>
                  <span v-else-if="column.key === 'progress'">{{ record.summary.processed }} /
                    {{ record.summary.total }}</span>
                  <span v-else-if="column.key === 'created'">{{
                    displayTime(record.created_at)
                  }}</span>
                  <Button
                    v-else-if="column.key === 'actions'"
                    type="link"
                    @click="showRun(record as BulkExchangeRun)"
                    >
{{ $t('bulk-exchange.details') }}
</Button>
                </template>
              </Table>
              <CatalogPagination
                v-if="runs.data.value"
                :current="page"
                :page-size="size"
                :total="runs.data.value.total"
                @change="
                  (current, pageSize) => {
                    page = current;
                    size = pageSize;
                  }
                "
              />
            </div>
          </div>
        </TabPane>
      </Tabs>
    </div>
    <template #footer>
      <Button :disabled="action.saving.value" @click="close()">
{{
        $t('bulk-exchange.close')
      }}
</Button>
      <Button
        v-if="!runId && activeTab === 'import' && canImport"
        type="primary"
        :disabled="!file"
        :loading="action.saving.value"
        @click="startImport"
      >
        {{ $t('bulk-exchange.precheck') }}
      </Button>
      <Button
        v-if="!runId && activeTab === 'export'"
        type="primary"
        :loading="action.saving.value"
        @click="startExport"
      >
        {{ $t('bulk-exchange.startExport') }}
      </Button>
    </template>
  </Modal>
</template>
