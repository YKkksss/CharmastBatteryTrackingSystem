<script lang="ts" setup>
import type { TableColumnsType, TableProps } from 'ant-design-vue';

import type {
  GlobalModelQr,
  ModelQr,
  ModelQrExportFormat,
  ModelQrOutputSize,
} from '#/api/core/model-qr';

import { computed, onActivated, ref, useTemplateRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useVbenModal } from '@vben/common-ui';
import {
  Copy,
  Eraser,
  Plus,
  RotateCw,
  Search,
  SquarePen,
} from '@vben/icons';

import { useClipboard } from '@vueuse/core';
import {
  Alert,
  Button,
  Empty,
  Form,
  FormItem,
  Input,
  message,
  Select,
  Table,
  Tag,
} from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { maxQrBatches } from '#/api/core/qr';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import CatalogPicker from './catalog-picker.vue';
import { modelOptions } from './catalog-choices';
import { useCatalogEditor } from './catalog-editor-state';
import {
  displayTime,
  pageIn,
  pageSizeIn,
  paramText,
  queryValues,
  useCatalogBrand,
  useCatalogLoad,
  useTableSearch,
} from './catalog-state';
import { modelLabel } from './model-label';
import ModelQrEditor from './model-qr-editor.vue';
import ModelQrExportModal from './model-qr-export-modal.vue';
import ModelQrPreview from './model-qr-preview.vue';
import QrCreationFields from './qr-creation-fields.vue';
import QrNameCell from './qr-name-cell.vue';
import { useModelQrExport } from './use-model-qr-export';

const route = useRoute();
const router = useRouter();
const workspace = useCatalogBrand('CatalogLinks', { allowAllBrands: true });
const { brand, brandError, brandLoading, brands, modelCreationBrandOptions } =
  workspace;
const clipboard = useClipboard({ legacy: true });
const { administrator: isAdmin, allows } = useStaffPermissions();
const canCreate = computed(() => allows('model.qr.create'));
const canExport = computed(() => allows('qr.export.bulk'));
const canManage = computed(
  () => isAdmin.value || allows('model.qr.edit') || allows('model.qr.submit'),
);

const preview = useTemplateRef('preview');
const editor = useTemplateRef('editor');
const search = ref('');
const term = computed(() => paramText(route.query.q).slice(0, 120));
const model = computed(() => paramText(route.query.model));
const brandKey = computed(() => paramText(route.query.brand));
const page = computed(() => pageIn(route.query.page));
const pageSize = computed(() => pageSizeIn(route.query.page_size));
const selectedIds = ref<string[]>([]);
const { exportError, exporting, exportRunId, exportSelected } =
  useModelQrExport();

const brandOptions = computed(() => [
  { label: $t('catalog.allBrands'), value: '' },
  ...(brands.value ?? []).map((item) => ({
    label: item.internal_name,
    value: item.code,
  })),
]);
const missingBrand = computed(
  () => Boolean(brandKey.value) && !brand.value && !brandLoading.value,
);
const key = computed(() => {
  if (brandLoading.value || brandError.value || missingBrand.value)
    return undefined;
  return [
    brand.value?.id,
    model.value,
    term.value,
    page.value,
    pageSize.value,
  ] as const;
});
const { data, error, loading, reload } = useCatalogLoad(
  key,
  ([brandId, modelId, q, current, size], signal) =>
    modelQrApi.globalList(
      {
        brand_id: brandId,
        model_id: modelId || undefined,
        q: q || undefined,
        page: current,
        page_size: size,
      },
      signal,
    ),
);

const initialModel = computed(() => {
  const row = data.value?.items.find((item) => item.model_id === model.value);
  if (!row) return undefined;
  const label = modelLabel(row.model_name, row.factory_model);
  return {
    label: brand.value ? label : `${row.brand_name} · ${label}`,
    value: row.model_id,
  };
});

const columns = computed<TableColumnsType<GlobalModelQr>>(() => [
  { title: $t('catalog.brand'), dataIndex: 'brand_name', width: 110 },
  { title: $t('catalog.brandModel'), dataIndex: 'model_name', width: 130 },
  { title: $t('model-qr.name'), key: 'name', width: 145 },
  { title: $t('model-qr.qr'), key: 'qr', width: 120 },
  { title: $t('model-qr.qrAddress'), key: 'url' },
  { title: $t('model-qr.requestedQuantity'), key: 'requested_quantity', width: 105 },
  { title: $t('model-qr.poNumber'), key: 'po_number', width: 127 },
  { title: $t('model-qr.snCode'), key: 'sn_code', width: 137 },
  { title: $t('model-qr.qrCreatedAt'), key: 'created_at', width: 160 },
  { title: $t('model-qr.createdBy'), key: 'created_by', width: 130 },
  { title: $t('model-qr.exportStatusLabel'), key: 'export', width: 120 },
  { title: $t('model-qr.lastVerified'), key: 'verified', width: 170 },
]);
const exportColors = {
  failed: 'error',
  queued: 'default',
  running: 'processing',
  succeeded: 'success',
};
const rowSelection = computed<TableProps<GlobalModelQr>['rowSelection']>(
  () => ({
    selectedRowKeys: selectedIds.value,
    preserveSelectedRowKeys: true,
    getCheckboxProps: () => ({ disabled: exporting.value }),
    onChange(keys) {
      if (keys.length > maxQrBatches) {
        message.warning($t('qr.selectionLimit', { count: maxQrBatches }));
        return;
      }
      selectedIds.value = keys.map(String);
    },
  }),
);

const createBrandId = ref<string>();
const formFields = useTemplateRef('formFields');
const createModelId = ref<string>();
const {
  error: createError,
  idempotencyKey,
  persist,
  reset: resetCreation,
  saving: creating,
} = useCatalogEditor();
const [CreateModal, createModalApi] = useVbenModal({
  onBeforeClose: () => !creating.value,
  onClosed() {
    createBrandId.value = undefined;
    createModelId.value = undefined;
    resetCreation();
  },
  onConfirm: createQr,
});

onActivated(() => {
  if (data.value) reload();
});
watch(term, (q) => (search.value = q), { immediate: true });
watch([brandKey, model, term], () => (selectedIds.value = []));
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  if (route.name === 'CatalogLinksHome') navigate({});
});

function navigate(changes: Record<string, number | string | undefined>) {
  scheduleSearch.cancel();
  const q = search.value.trim();
  void router.replace({
    name: 'CatalogLinksHome',
    query: queryValues({
      brand: brandKey.value,
      model: model.value,
      q,
      page_size: pageSize.value,
      ...changes,
      page: q !== term.value ? 1 : changes.page,
    }),
  });
}

function resetFilters() {
  search.value = '';
  navigate({ brand: '', model: '' });
}

function modelsForFilter(q: string, signal: AbortSignal) {
  if (brand.value) return modelOptions(brand.value.id, q, signal);
  return modelQrApi.modelOptions({ q: q || undefined, page: 1, page_size: 50 }, signal)
    .then((result) => result.items.map((item) => ({
      label: `${item.brand_name} · ${modelLabel(item.brand_model, item.factory_model)}`,
      value: item.id,
    })));
}

function modelsForCreation(q: string, signal: AbortSignal) {
  return createBrandId.value
    ? modelOptions(createBrandId.value, q, signal)
    : Promise.resolve([]);
}

function changeCreationBrand(value: unknown) {
  createBrandId.value = typeof value === 'string' ? value : undefined;
  createModelId.value = undefined;
  resetCreation();
}

function openCreation() {
  const activeBrand =
    brand.value?.status === 'active' ? brand.value : undefined;
  createBrandId.value = activeBrand?.id;
  createModelId.value = activeBrand ? model.value || undefined : undefined;
  createModalApi.open();
}

async function showCreated(brandId: string, modelId: string, qr: ModelQr) {
  await createModalApi.close();
  const createdBrand = brands.value?.find((item) => item.id === brandId);
  const hiddenByFilters =
    term.value ||
    (brand.value && brand.value.id !== brandId) ||
    (model.value && model.value !== modelId);
  if (hiddenByFilters || page.value !== 1) {
    search.value = '';
    navigate({
      brand: hiddenByFilters ? createdBrand?.code : brandKey.value,
      model: hiddenByFilters ? undefined : model.value,
      page: 1,
    });
  } else {
    reload();
  }
  preview.value?.open(brandId, modelId, qr);
}

async function createQr() {
  const brandId = createBrandId.value;
  const modelId = createModelId.value;
  const input = formFields.value?.input;
  if (!canCreate.value || !brandId || !modelId || !input) return;
  await persist(
    () =>
      modelQrApi.create(brandId, modelId, idempotencyKey({ brandId, modelId, ...input }), input),
    (qr) => void showCreated(brandId, modelId, qr),
  );
}

function editPage(row: GlobalModelQr) {
  if (!canEditPage(row)) return;
  editor.value?.open({
    brandCode: row.brand_code,
    brandId: row.brand_id,
    brandName: row.brand_name || row.brand_code,
    qr: row,
    modelId: row.model_id,
    modelName: row.model_name || '',
  });
}

function canEditPage(row: GlobalModelQr) {
  return (
    canManage.value &&
    brands.value?.some(
      (item) => item.id === row.brand_id && item.status === 'active',
    )
  );
}

function refreshAfterRemoval(id: string) {
  selectedIds.value = selectedIds.value.filter((selected) => selected !== id);
  if (data.value?.items.length === 1 && page.value > 1) {
    navigate({ page: page.value - 1 });
    return;
  }
  reload();
}

async function copyLink(url: string) {
  try {
    await clipboard.copy(url);
    if (clipboard.copied.value) message.success($t('catalog.routeCopied'));
    else message.error($t('catalog.routeCopyFailed'));
  } catch {
    message.error($t('catalog.routeCopyFailed'));
  }
}

async function exportCodes(formats: ModelQrExportFormat[], size: ModelQrOutputSize) {
  if (!canExport.value) return;
  const success = await exportSelected(selectedIds.value, formats, size);
  if (success) selectedIds.value = [];
  reload();
}
</script>

<template>
  <CatalogPage
    allow-all-brands
    :brand-error="brandError"
    :brand-loading="brandLoading"
    :title="$t('qr.title')"
    :description="$t('qr.modelListDescription')"
    @retry="workspace.reloadBrands"
  >
    <template #actions>
      <Button
        v-if="canExport && exportRunId"
        :href="
          router.resolve({
            name: 'CatalogQrExport',
            params: { jobId: exportRunId },
            query: route.query,
          }).href
        "
        rel="noopener"
        target="_blank"
      >
        {{ $t('qr.viewRun') }}
      </Button>
      <ModelQrExportModal
        v-if="canExport && selectedIds.length"
        :count="selectedIds.length"
        :loading="exporting"
        @confirm="exportCodes"
      />
      <Button v-if="canCreate" type="primary" @click="openCreation">
        <template #icon><Plus class="size-4" /></template>
        {{ $t('model-qr.create') }}
      </Button>
    </template>
    <Alert
      v-if="exportError"
      class="mb-3"
      :message="exportError"
      show-icon
      type="error"
    />
    <section class="overflow-hidden rounded-lg border border-border bg-card">
      <form
        class="flex flex-wrap items-center gap-2 p-3"
        @submit.prevent="applySearch"
      >
        <Select
          class="!w-36"
          :aria-label="$t('catalog.brand')"
          :options="brandOptions"
          :value="brand?.code ?? brandKey"
          @change="
            (value) => navigate({ brand: String(value ?? ''), model: '' })
          "
        />
        <CatalogPicker
          class="!w-56"
          :label="$t('catalog.model')"
          :scope="brand?.id ?? 'all-models'"
          :load="modelsForFilter"
          :dropdown-match-select-width="false"
          :initial="initialModel"
          :value="model || undefined"
          @update:value="(value) => navigate({ model: value })"
        />
        <Input
          v-model:value="search"
          class="!w-52"
          allow-clear
          :maxlength="120"
          :aria-label="$t('qr.modelListSearch')"
          :placeholder="$t('qr.modelListSearch')"
          @press-enter.prevent="applySearch"
          @update:value="() => scheduleSearch()"
        >
          <template #prefix
            ><Search class="size-4 text-muted-foreground"
          /></template>
        </Input>
        <Button html-type="submit">{{ $t('catalog.filter') }}</Button>
        <Button type="text" @click="resetFilters">
          <template #icon
            ><Eraser aria-hidden="true" class="size-4"
          /></template>
          {{ $t('qr.reset') }}
        </Button>
        <Button class="ml-auto" :disabled="loading" @click="reload">
          <template #icon
            ><RotateCw aria-hidden="true" class="size-4"
          /></template>
          {{ $t('catalog.reload') }}
        </Button>
      </form>
      <Alert
        v-if="missingBrand || error"
        class="m-3"
        :message="error || $t('catalog.brandMissing')"
        show-icon
        type="error"
      />
      <Table
        v-else
        class="catalog-table"
        :columns="columns"
        :data-source="data?.items ?? []"
        :loading="{ spinning: loading, delay: 200 }"
        :pagination="false"
        :row-selection="canExport ? rowSelection : undefined"
        :scroll="{ x: 1740 }"
        table-layout="fixed"
        row-key="id"
        size="middle"
      >
        <template #emptyText>
          <Empty
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
            :description="$t('catalog.noItems')"
          />
        </template>
        <template #bodyCell="{ column, record }">
          <QrNameCell
            v-if="column.key === 'name'"
            :qr="record as GlobalModelQr"
            :model-name="record.model_name || '—'"
            :editable="allows('model.qr.edit')"
            @saved="reload"
          />
          <span v-else-if="column.dataIndex === 'brand_name'" class="wrap-anywhere">
            {{ record.brand_name || '—' }}
          </span>
          <span v-else-if="column.dataIndex === 'model_name'" class="break-all">
            {{ record.model_name || '—' }}
          </span>
          <span v-else-if="column.key === 'created_by'" class="break-all">
            {{ record.created_by_name || '—' }}
          </span>
          <div
            v-else-if="column.key === 'qr'"
            class="flex flex-col items-center gap-1"
          >
            <button
              v-if="record.url"
              type="button"
              class="grid cursor-zoom-in place-items-center rounded-md border border-border bg-white p-0.5 hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              :aria-label="$t('content-editor.preview')"
              :title="$t('content-editor.preview')"
              @click="
                preview?.open(
                  record.brand_id,
                  record.model_id,
                  record as GlobalModelQr,
                )
              "
            >
              <img
                :src="
                  modelQrApi.thumbnail(
                    record.brand_id,
                    record.model_id,
                    record.id,
                  )
                "
                :alt="$t('model-qr.qr')"
                class="block size-[57px]"
                width="57"
                height="57"
              />
            </button>
            <span v-else class="text-muted-foreground">—</span>
            <Button
              v-if="canEditPage(record as GlobalModelQr)"
              type="link"
              size="small"
              class="!p-0"
              @click="editPage(record as GlobalModelQr)"
            >
              <template #icon
                ><SquarePen aria-hidden="true" class="size-4"
              /></template>
              {{ $t('content-editor.batchEdit') }}
            </Button>
          </div>
          <div v-else-if="column.key === 'url'" class="flex items-start gap-1">
            <code class="min-w-0 break-all text-xs">{{
              record.url || '—'
            }}</code>
            <Button
              v-if="record.url"
              type="text"
              size="small"
              :aria-label="$t('qr.copy')"
              :title="$t('qr.copy')"
              @click="copyLink(record.url)"
            >
              <template #icon
                ><Copy aria-hidden="true" class="size-4"
              /></template>
            </Button>
          </div>
          <span v-else-if="column.key === 'requested_quantity'" class="tabular-nums">
            {{ record.requested_quantity ?? '—' }}
          </span>
          <span
            v-else-if="column.key === 'po_number' || column.key === 'sn_code'"
            class="break-all"
          >{{ record[column.key] || '—' }}</span>
          <time v-else-if="column.key === 'created_at'" :datetime="record.created_at">
            {{ displayTime(record.created_at) }}
          </time>
          <template v-else-if="column.key === 'export'">
            <Tag
              v-if="record.export_status"
              class="m-0"
              :color="
                exportColors[record.export_status as keyof typeof exportColors]
              "
            >
              {{ $t('model-qr.exportStatus.' + record.export_status) }}
            </Tag>
            <span v-else class="text-muted-foreground">—</span>
          </template>
          <span v-else-if="column.key === 'verified'">
            {{
              record.last_verified_at
                ? displayTime(record.last_verified_at)
                : '—'
            }}
          </span>
        </template>
      </Table>
      <CatalogPagination
        v-if="data"
        :current="page"
        :page-size="pageSize"
        :total="data.total"
        @change="
          (current, size) => navigate({ page: current, page_size: size })
        "
      />
    </section>
    <CreateModal
      centered
      class="w-[560px] max-w-full"
      :fullscreen-button="false"
      :submitting="creating"
      :confirm-disabled="!createBrandId || !createModelId || !formFields?.input"
      :confirm-text="$t('model-qr.generate')"
      :title="$t('model-qr.create')"
    >
      <Alert
        v-if="createError"
        class="mb-3"
        :message="createError"
        show-icon
        type="error"
      />
      <Form layout="vertical">
        <FormItem required :label="$t('catalog.brand')">
          <Select
            :aria-label="$t('catalog.brand')"
            :disabled="creating"
            :options="modelCreationBrandOptions"
            :placeholder="$t('catalog.brand')"
            :value="createBrandId"
            option-filter-prop="label"
            show-search
            @change="changeCreationBrand"
          />
        </FormItem>
        <FormItem required :label="$t('catalog.brandModel')">
          <CatalogPicker
            :disabled="!createBrandId || creating"
            :label="$t('catalog.brandModel')"
            :load="modelsForCreation"
            :dropdown-match-select-width="false"
            :initial="createBrandId === brand?.id ? initialModel : undefined"
            :scope="createBrandId ?? ''"
            v-model:value="createModelId"
          />
        </FormItem>
        <QrCreationFields v-if="createModelId" :key="createModelId" ref="formFields" :brand="createBrandId"
          :model="createModelId" :disabled="creating" />
      </Form>
    </CreateModal>
    <ModelQrPreview ref="preview" />
    <ModelQrEditor
      ref="editor"
      :items="data?.items"
      @saved="reload"
      @removed="refreshAfterRemoval"
    />
  </CatalogPage>
</template>
