<script lang="ts" setup>
import { ArrowLeft, Eraser, ListFilter, RotateCw, Search } from '@vben/icons';

import type { Dayjs } from 'dayjs';
import type { TableColumnsType } from 'ant-design-vue';

import type { AuditRecord } from '#/api/core/audit';

import { computed, reactive, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { $te } from '@vben/locales';

import {
  Alert,
  Button,
  Card,
  DatePicker,
  Descriptions,
  DescriptionsItem,
  Empty,
  Input,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';
import dayjs from 'dayjs';

import { queryAudit, readAudit } from '#/api/core/audit';
import { getBrandsApi } from '#/api/core/brands';
import ReadonlyValue from '#/components/readonly-value.vue';
import StaffPage from '#/components/staff-page.vue';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import {
  displayTime,
  pageIn,
  pageSizeIn,
  paramText,
  queryValues,
  useCatalogLoad,
  useTableSearch,
} from '../catalog/catalog-state';

const { RangePicker } = DatePicker;
const route = useRoute();
const router = useRouter();
const id = computed(() => paramText(route.params.eventId) || undefined);
const page = computed(() => pageIn(route.query.page));
const size = computed(() => pageSizeIn(route.query.page_size));
const filterFields = [
  'brand_id',
  'object_kind',
  'object_id',
  'object_id_contains',
  'actor_id',
  'actor_id_contains',
  'action',
  'outcome',
  'from',
  'to',
] as const;
function readFilters(query: Record<string, unknown>) {
  return Object.fromEntries(
    filterFields.map((key) => [key, paramText(query[key])]),
  ) as Record<(typeof filterFields)[number], string>;
}
const filters = computed(() => readFilters(route.query));
const form = reactive(readFilters({}));
watch(filters, (value) => Object.assign(form, value), { immediate: true });
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  if (route.name === 'AuditEvents') navigate();
});
const range = computed<[Dayjs, Dayjs] | undefined>(() => {
  const start = dayjs(form.from);
  const end = dayjs(form.to);
  return form.from && form.to && start.isValid() && end.isValid()
    ? [start, end]
    : undefined;
});

const list = useCatalogLoad(
  computed(() =>
    id.value
      ? undefined
      : {
          ...Object.fromEntries(
            Object.entries(filters.value).filter(([, value]) => value),
          ),
          page: page.value,
          page_size: size.value,
        },
  ),
  queryAudit,
);
const detail = useCatalogLoad(id, readAudit);
const brands = useCatalogLoad(
  computed(() => true),
  async (_enabled, signal) => {
    const items = [];
    for (let next = 1; ; next += 1) {
      const result = await getBrandsApi(next, signal);
      items.push(...result.items);
      if (!result.items.length || items.length >= result.total) return items;
    }
  },
);
const brandOptions = computed(() =>
  (brands.data.value ?? []).map((item) => ({
    label: item.internal_name,
    value: item.id,
  })),
);
const listing = list.data;
const event = detail.data;
const loading = computed(() =>
  id.value ? detail.loading.value : list.loading.value,
);
const error = computed(() =>
  id.value ? detail.error.value : list.error.value,
);
const { rowSelection } = usePageRowSelection(() => listing.value?.items);
const columns = computed<TableColumnsType<AuditRecord>>(() => [
  { title: $t('audit.time'), key: 'time', width: 168 },
  { title: $t('audit.brand'), key: 'brand', width: 146 },
  { title: $t('audit.operator'), key: 'actor', width: 155 },
  { title: $t('audit.object'), key: 'object', width: 250 },
  { title: $t('audit.action'), key: 'action', width: 164 },
  { title: $t('audit.outcome'), key: 'outcome', width: 108 },
]);

function label(group: string, value: string) {
  const path = `audit.${group}.${value}`;
  return $te(path) ? $t(path) : value;
}
function choices(group: string, keys: string[]) {
  return keys.map((value) => ({ value, label: label(group, value) }));
}
const actions = computed(() =>
  choices('actions', [
    'brand_create',
    'brand_update',
    'brand_profile_update',
    'brand_delete',
    'model_create',
    'model_update',
    'model_copy',
    'model_default_basics_update',
    'model_template_bind',
    'product_template_create',
    'product_template_update',
    'batch_content_update',
    'variant_create',
    'variant_update',
    'batch_create',
    'batch_update',
    'batch_delete_test',
    'bulk_import_confirm',
    'batch_route_reserve',
    'batch_legacy_route_register',
    'batch_qr_export',
    'batch_qr_download',
    'file_create',
    'file_reuse',
  ]),
);
const kinds = computed(() =>
  choices('objects', [
    'brand_workspace',
    'brand_template',
    'product_models',
    'model_variants',
    'production_batches',
    'model_default',
    'bulk_runs',
    'batch_routes',
    'legacy_qr_routes',
    'qr_export',
    'library_files',
  ]),
);
const outcomes = computed(() => choices('outcomes', ['success', 'blocked']));

function brandName(brandId: string) {
  return (
    brandOptions.value.find((brand) => brand.value === brandId)?.label ??
    brandId
  );
}
function changeRange(
  value: [Dayjs | string | null, Dayjs | string | null] | null,
) {
  form.from = value?.[0] ? dayjs(value[0]).toISOString() : '';
  form.to = value?.[1] ? dayjs(value[1]).toISOString() : '';
  applySearch();
}

function searchId(field: 'actor_id' | 'object_id', value: string) {
  form[field] = '';
  form[`${field}_contains`] = value;
  void scheduleSearch();
}

function navigate(values = form, current = 1, pageSize = size.value) {
  scheduleSearch.cancel();
  const input = Object.fromEntries(
    filterFields.map((key) => [key, paramText(values[key]).trim()]),
  );
  void router.replace({
    name: 'AuditEvents',
    query: queryValues({ ...input, page: current, page_size: pageSize }),
  });
}

function paginate(next: number, perPage: number) {
  if (
    filterFields.some(
      (key) => paramText(form[key]).trim() !== filters.value[key],
    )
  ) {
    navigate(form, 1, perPage);
  } else {
    navigate(filters.value, next, perPage);
  }
}

function reset() {
  Object.assign(form, readFilters({}));
  navigate();
}
function reload() {
  if (id.value) detail.reload();
  else list.reload();
}
</script>

<template>
  <StaffPage>
    <header class="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-[26px] font-semibold leading-tight">
          {{ $t(id ? 'audit.details' : 'audit.title') }}
        </h1>
        <p v-if="!id" class="mt-2 text-sm text-muted-foreground">
          {{ $t('audit.subtitle') }}
        </p>
      </div>
      <Button
        v-if="id"
        @click="router.push({ name: 'AuditEvents', query: route.query })"
        ><template #icon
          ><ArrowLeft aria-hidden="true" class="size-4"
        /></template>
        {{ $t('audit.back') }}
      </Button>
      <div v-else class="flex gap-2">
        <Button @click="reset"
          ><template #icon
            ><Eraser aria-hidden="true" class="size-4" /></template
          >{{ $t('audit.reset') }}</Button
        >
        <Button type="primary" @click="applySearch"
          ><template #icon
            ><Search aria-hidden="true" class="size-4" /></template
          >{{ $t('audit.apply') }}</Button
        >
      </div>
    </header>
    <Alert v-if="error" class="mb-3" :message="error" show-icon type="error">
      <template #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <template v-if="id">
      <Skeleton v-if="loading && !event" active />
      <div
        v-else-if="event"
        class="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_300px]"
      >
        <Card :title="$t('audit.record')" size="small">
          <Descriptions
            :column="2"
            class="readonly-descriptions"
            size="small"
            layout="vertical"
          >
            <DescriptionsItem
              v-for="{ key, value } in [
                { key: 'time', value: displayTime(event.occurred_at) },
                { key: 'brand', value: brandName(event.brand_id) },
                { key: 'operator', value: event.actor.name },
                { key: 'action', value: label('actions', event.action) },
                {
                  key: 'object',
                  value: `${label('objects', event.object.kind)} · ${event.object.id}`,
                },
              ]"
              :key="key"
              :label="$t(`audit.${key}`)"
            >
              <ReadonlyValue :label="$t(`audit.${key}`)" :value="value" />
            </DescriptionsItem>
            <DescriptionsItem :label="$t('audit.outcome')">
              <Tag :color="event.outcome === 'success' ? 'green' : 'orange'">{{
                label('outcomes', event.outcome)
              }}</Tag>
            </DescriptionsItem>
          </Descriptions>
        </Card>
        <Card :title="$t('audit.related')" size="small">
          <Descriptions :column="1" size="small" layout="vertical">
            <DescriptionsItem v-if="event.reason" :label="$t('audit.reason')">
              <ReadonlyValue
                :label="$t('audit.reason')"
                :value="event.reason"
              />
            </DescriptionsItem>
            <DescriptionsItem :label="$t('audit.correlation')">
              <ReadonlyValue
                :label="$t('audit.correlation')"
                :value="event.correlation_id"
              />
            </DescriptionsItem>
          </Descriptions>
        </Card>
      </div>
    </template>
    <div v-else class="overflow-hidden rounded-lg border border-border bg-card">
      <form class="flex flex-wrap gap-2 p-3" @submit.prevent="applySearch">
        <Select
          v-model:value="form.brand_id"
          :aria-label="$t('audit.brand')"
          :options="brandOptions"
          :placeholder="$t('audit.allBrands')"
          :loading="brands.loading.value"
          class="w-36"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="applySearch"
        />
        <Select
          v-model:value="form.object_kind"
          :aria-label="$t('audit.object')"
          :options="kinds"
          :placeholder="$t('audit.object')"
          class="w-32"
          allow-clear
          @change="applySearch"
        />
        <Input
          :value="form.object_id_contains || form.object_id"
          :aria-label="$t('audit.objectId')"
          :placeholder="$t('audit.objectId')"
          :maxlength="128"
          class="!w-40"
          allow-clear
          @press-enter.prevent="applySearch"
          @update:value="(value) => searchId('object_id', value)"
        />
        <Input
          :value="form.actor_id_contains || form.actor_id"
          :aria-label="$t('audit.actorId')"
          :placeholder="$t('audit.actorId')"
          :maxlength="36"
          class="!w-40"
          allow-clear
          @press-enter.prevent="applySearch"
          @update:value="(value) => searchId('actor_id', value)"
        />
        <Select
          v-model:value="form.action"
          :aria-label="$t('audit.action')"
          :options="actions"
          :placeholder="$t('audit.action')"
          class="w-40"
          allow-clear
          @change="applySearch"
        />
        <Select
          v-model:value="form.outcome"
          :aria-label="$t('audit.outcome')"
          :options="outcomes"
          :placeholder="$t('audit.outcome')"
          class="w-24"
          allow-clear
          @change="applySearch"
        />
        <RangePicker
          :aria-label="$t('audit.time')"
          class="w-[305px]"
          :placeholder="[$t('audit.from'), $t('audit.to')]"
          :value="range"
          :show-time="{ format: 'HH:mm' }"
          format="YYYY-MM-DD HH:mm"
          @change="changeRange"
        />
      </form>
      <Skeleton v-if="loading && !listing" class="p-4" active />
      <Table
        v-else-if="listing"
        :columns="columns"
        :row-selection="rowSelection"
        :data-source="listing.items"
        :loading="{ spinning: loading, delay: 200 }"
        :pagination="false"
        :scroll="{ x: 1000 }"
        row-key="id"
      >
        <template #emptyText>
          <Empty
            :description="$t('audit.empty')"
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
          />
        </template>
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'time'">{{
            displayTime(record.occurred_at)
          }}</template>
          <template v-else-if="column.key === 'brand'">{{
            brandName(record.brand_id)
          }}</template>
          <template v-else-if="column.key === 'actor'">
            <Button
              v-if="record.actor.id"
              class="!px-0"
              type="link"
              :title="$t('audit.filterActor')"
              @click="
                navigate({
                  ...form,
                  actor_id: record.actor.id,
                  actor_id_contains: '',
                })
              "
              ><template #icon
                ><ListFilter aria-hidden="true" class="size-4"
              /></template>
              {{ record.actor.name }}
            </Button>
            <span v-else>{{ record.actor.name }}</span>
          </template>
          <template v-else-if="column.key === 'object'">
            {{ label('objects', record.object.kind) }}
            <div class="break-all font-mono text-xs text-muted-foreground">
              {{ record.object.id }}
            </div>
          </template>
          <RouterLink
            v-else-if="column.key === 'action'"
            class="text-primary hover:underline"
            :to="{
              name: 'AuditEvent',
              params: { eventId: record.id },
              query: route.query,
            }"
          >
            {{ label('actions', record.action) }}
          </RouterLink>
          <Tag
            v-else-if="column.key === 'outcome'"
            :color="record.outcome === 'success' ? 'green' : 'orange'"
          >
            {{ label('outcomes', record.outcome) }}
          </Tag>
        </template>
      </Table>
      <CatalogPagination
        v-if="listing"
        :current="page"
        :page-size="size"
        :total="listing.total"
        @change="paginate"
      />
    </div>
  </StaffPage>
</template>
