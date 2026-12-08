<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { CatalogBatch } from '#/api/core/catalog';
import type { BatchLink } from '#/api/core/qr';

import { computed, onScopeDispose, ref, useTemplateRef } from 'vue';

import { Eye, Plus, QrCode, RotateCw, Search, SquarePen } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import { Alert, Button, Empty, Input, Table } from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { canPreprintLink, qrApi } from '#/api/core/qr';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import BatchQrDialog from './batch-qr-dialog.vue';
import CatalogPagination from './catalog-pagination.vue';
import { useCatalogLoad, useTableSearch } from './catalog-state';
import ModelBatchQrActions from './model-batch-qr-actions.vue';

const props = defineProps<{
  brandId: string;
  canEdit: boolean;
  modelId: string;
}>();
const emit = defineEmits<{
  create: [];
  edit: [batch: CatalogBatch];
  qrGenerated: [];
  view: [batchId: string];
}>();
const userStore = useUserStore();
const canExportQr = computed(
  () => userStore.userInfo?.roles?.includes('admin') === true,
);
const qrDialog = useTemplateRef('qrDialog');
const page = ref(1);
const pageSize = ref(20);
const search = ref('');
const term = ref('');
const editingId = ref('');
const editError = ref('');
let editRequest: AbortController | undefined;
onScopeDispose(() => editRequest?.abort());

const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  page.value = 1;
  term.value = search.value.trim();
});
const query = computed(() => ({
  brand_id: props.brandId,
  include_preview: true,
  model_id: props.modelId,
  page: page.value,
  page_size: pageSize.value,
  q: term.value || undefined,
}));
const { data, error, loading, reload } = useCatalogLoad(query, qrApi.links);
const columns = computed<TableColumnsType<BatchLink>>(() => [
  { title: $t('catalog.batchCode'), dataIndex: 'batch_code', width: 170 },
  { title: $t('catalog.batchMonth'), key: 'month', width: 115 },
  { title: $t('catalog.color'), key: 'color', width: 110 },
  { title: $t('catalog.usage'), key: 'usage', width: 80 },
  { title: $t('qr.batchQr'), key: 'qr', align: 'center', width: 140 },
  { title: $t('catalog.operations'), key: 'action', width: 145 },
]);

function paginate(current: number, size: number) {
  pageSize.value = size;
  if (search.value.trim() !== term.value) applySearch();
  else page.value = current;
}

function showQr(row: BatchLink) {
  qrDialog.value?.open(row.batch_id, row.preview_png ?? undefined);
}

function refreshAfterQr() {
  reload();
  emit('qrGenerated');
}

async function editBatch(batchId: string) {
  if (editingId.value) return;
  const request = new AbortController();
  editRequest = request;
  editingId.value = batchId;
  editError.value = '';
  try {
    const batch = await catalogApi.batch(
      props.brandId,
      batchId,
      request.signal,
    );
    if (request.signal.aborted) return;
    if (batch.status === 'active' && batch.draft_state !== 'pending_review') {
      emit('edit', batch);
    } else {
      emit('view', batchId);
    }
  } catch (reason) {
    if (!request.signal.aborted) {
      editError.value = getApiMessage(reason, $t('catalog.loadFailed'));
    }
  } finally {
    editingId.value = '';
  }
}

defineExpose({ reload });
</script>

<template>
  <section class="overflow-hidden rounded-lg border border-border bg-card">
    <header class="flex flex-wrap items-center justify-between gap-3 p-3">
      <form
        class="flex flex-wrap items-center gap-2"
        @submit.prevent="applySearch"
      >
        <Input
          v-model:value="search"
          class="!w-48 max-w-full"
          :aria-label="$t('catalog.batchCode')"
          :maxlength="120"
          :placeholder="$t('catalog.batchCode')"
          allow-clear
          @update:value="() => scheduleSearch()"
        >
          <template #prefix
            ><Search class="size-4 text-muted-foreground"
          /></template>
        </Input>
        <Button html-type="submit">
          <template #icon
            ><Search aria-hidden="true" class="size-4"
          /></template>
          {{ $t('catalog.filter') }}
        </Button>
      </form>
      <div class="flex flex-wrap items-center gap-2">
        <ModelBatchQrActions
          v-if="canExportQr"
          :brand-id="brandId"
          :model-id="modelId"
          @generated="refreshAfterQr"
        />
        <Button v-if="canEdit" type="primary" @click="emit('create')">
          <template #icon><Plus aria-hidden="true" class="size-4" /></template>
          {{ $t('catalog.createBatch') }}
        </Button>
      </div>
    </header>
    <Alert
      v-if="error || editError"
      class="m-3"
      :message="error || editError"
      show-icon
      type="error"
    >
      <template v-if="error" #action>
        <Button size="small" @click="reload">
          <template #icon
            ><RotateCw aria-hidden="true" class="size-4"
          /></template>
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </Alert>
    <Table
      class="model-batch-table"
      :columns="columns"
      :data-source="data?.items"
      :loading="{ spinning: loading, delay: 200 }"
      :pagination="false"
      :scroll="{ x: 770 }"
      row-key="batch_id"
      size="middle"
      table-layout="fixed"
    >
      <template #emptyText>
        <Empty
          :description="$t(term ? 'catalog.noMatch' : 'catalog.noItems')"
          :image="Empty.PRESENTED_IMAGE_SIMPLE"
        />
      </template>
      <template #bodyCell="{ column, record }">
        <span v-if="column.key === 'month'">{{
          record.manufacture_month?.slice(0, 7) || '—'
        }}</span>
        <span v-else-if="column.key === 'color'">{{
          record.color_label || '—'
        }}</span>
        <span v-else-if="column.key === 'usage'">{{
          $t('catalog.' + record.usage_class)
        }}</span>
        <template v-else-if="column.key === 'qr'">
          <button
            v-if="record.preview_png && canExportQr"
            type="button"
            class="mx-auto grid cursor-zoom-in place-items-center rounded-md border border-border bg-white p-0.5 hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
            :aria-label="$t('qr.previewBatch', { code: record.batch_code })"
            :title="$t('qr.previewBatch', { code: record.batch_code })"
            @click="showQr(record as BatchLink)"
          >
            <img
              :src="record.preview_png"
              alt=""
              class="block size-[57px]"
              width="57"
              height="57"
            />
          </button>
          <img
            v-else-if="record.preview_png"
            :src="record.preview_png"
            :alt="$t('qr.previewAlt')"
            class="mx-auto block size-[57px] rounded-md border border-border bg-white"
            width="57"
            height="57"
          />
          <Button
            v-else-if="canExportQr"
            size="small"
            type="link"
            @click="showQr(record as BatchLink)"
          >
            <template #icon
              ><QrCode aria-hidden="true" class="size-4"
            /></template>
            {{
              $t(
                canPreprintLink(record as BatchLink) ||
                  record.blocked_reason === null
                  ? 'qr.generateBatch'
                  : 'qr.batchQr',
              )
            }}
          </Button>
          <span v-else class="text-muted-foreground">—</span>
        </template>
        <div
          v-else-if="column.key === 'action'"
          class="flex flex-wrap items-center gap-2"
        >
          <Button
            size="small"
            type="link"
            class="!p-0"
            @click="emit('view', record.batch_id)"
          >
            <template #icon><Eye aria-hidden="true" class="size-4" /></template>
            {{ $t('catalog.view') }}
          </Button>
          <Button
            v-if="canEdit"
            size="small"
            type="link"
            class="!p-0"
            :loading="editingId === record.batch_id"
            @click="editBatch(record.batch_id)"
          >
            <template #icon
              ><SquarePen aria-hidden="true" class="size-4"
            /></template>
            {{ $t('catalog.editModelAction') }}
          </Button>
        </div>
      </template>
    </Table>
    <CatalogPagination
      v-if="data"
      :current="page"
      :page-size="pageSize"
      :total="data.total"
      @change="paginate"
    />
    <BatchQrDialog
      v-if="canExportQr"
      ref="qrDialog"
      @generated="refreshAfterQr"
    />
  </section>
</template>

<style scoped>
.model-batch-table :deep(.ant-table-cell) {
  overflow-wrap: anywhere;
}
</style>
