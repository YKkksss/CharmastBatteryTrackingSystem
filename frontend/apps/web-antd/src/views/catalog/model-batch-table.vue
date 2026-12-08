<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { CatalogBatch } from '#/api/core/catalog';

import { computed, onScopeDispose, ref } from 'vue';

import { Eye, Plus, RotateCw, Search, SquarePen } from '@vben/icons';

import { Alert, Button, Empty, Input, Table } from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import CatalogPagination from './catalog-pagination.vue';
import { useCatalogLoad, useTableSearch } from './catalog-state';

const props = defineProps<{
  brandId: string;
  canCreate: boolean;
  canEdit: boolean;
  modelId: string;
}>();
const emit = defineEmits<{
  create: [];
  edit: [batch: CatalogBatch];
  view: [batchId: string];
}>();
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
  model_id: props.modelId,
  page: page.value,
  page_size: pageSize.value,
  q: term.value || undefined,
}));
const { data, error, loading, reload } = useCatalogLoad(
  query,
  (params, signal) => catalogApi.batches(props.brandId, params, signal),
);
const columns = computed<TableColumnsType<CatalogBatch>>(() => [
  { title: $t('catalog.batchCode'), dataIndex: 'batch_code', width: 170 },
  { title: $t('catalog.batchMonth'), key: 'month', width: 115 },
  { title: $t('catalog.color'), key: 'color', width: 110 },
  { title: $t('catalog.usage'), key: 'usage', width: 80 },
  { title: $t('catalog.operations'), key: 'action', width: 145 },
]);

function paginate(current: number, size: number) {
  pageSize.value = size;
  if (search.value.trim() !== term.value) applySearch();
  else page.value = current;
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
        <Button v-if="canCreate" type="primary" @click="emit('create')">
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
      row-key="id"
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
        <span v-if="column.dataIndex === 'batch_code'">{{
          record.batch_code || '—'
        }}</span>
        <span v-else-if="column.key === 'month'">{{
          record.manufacture_month?.slice(0, 7) || '—'
        }}</span>
        <span v-else-if="column.key === 'color'">{{
          record.color_names?.join(' / ') || record.color_name || '—'
        }}</span>
        <span v-else-if="column.key === 'usage'">{{
          $t('catalog.' + record.usage_class)
        }}</span>
        <div
          v-else-if="column.key === 'action'"
          class="flex flex-wrap items-center gap-2"
        >
          <Button
            size="small"
            type="link"
            class="!p-0"
            @click="emit('view', record.id)"
          >
            <template #icon><Eye aria-hidden="true" class="size-4" /></template>
            {{ $t('catalog.view') }}
          </Button>
          <Button
            v-if="canEdit"
            size="small"
            type="link"
            class="!p-0"
            :loading="editingId === record.id"
            @click="editBatch(record.id)"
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
  </section>
</template>

<style scoped>
.model-batch-table :deep(.ant-table-cell) {
  overflow-wrap: anywhere;
}
</style>
