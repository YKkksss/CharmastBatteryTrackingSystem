<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { BindingStatus, SiteBinding, SitePlatform } from '#/api/core/sites';

import { computed, reactive, ref } from 'vue';
import { ListFilter, RotateCw } from '@vben/icons';

import { Alert, Button, Input, Select, Table, Tag } from 'ant-design-vue';

import type { BrandWorkspace } from '#/api/core/brands';
import { bindingStatuses, sitesApi } from '#/api/core/sites';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import { displayTime, useCatalogLoad } from '../catalog/catalog-state';
import { bindingColors, platformLabel, platformOptions, tlsStatus } from './site-display';

const props = defineProps<{ brands: BrandWorkspace[] }>();
const emit = defineEmits<{ select: [brandId: string, domainId?: string, seo?: boolean] }>();
const filter = reactive<{
  brand_id?: string;
  host: string;
  platform?: SitePlatform;
  state?: BindingStatus;
}>({ host: '' });
const criteria = ref({ ...filter, page: 1, page_size: 20 });
const { data, error, loading, reload } = useCatalogLoad(criteria, sitesApi.list);
const brandOptions = computed(() =>
  props.brands.map((brand) => ({ label: brand.internal_name, value: brand.id })),
);
const platforms = computed(platformOptions);
const states = computed(() => bindingStatuses.map((value) => ({
  label: $t('sites.states.' + value),
  value,
})));
const columns = computed<TableColumnsType<SiteBinding>>(() => [
  { title: $t('sites.brand'), key: 'brand', width: 130 },
  { title: $t('sites.platform'), key: 'website', width: 130 },
  { title: $t('sites.host'), key: 'host', width: 190 },
  { title: $t('sites.state'), key: 'state', width: 145 },
  { title: 'HTTPS', key: 'tls', width: 110 },
  { title: $t('sites.lastCheck'), key: 'checked', width: 165 },
  { title: $t('sites.actions'), key: 'actions', width: 195, fixed: 'right' },
]);

function apply(page = 1, size = criteria.value.page_size) {
  criteria.value = { ...filter, host: filter.host.trim(), page, page_size: size };
}

function reset() {
  Object.assign(filter, { brand_id: undefined, host: '', platform: undefined, state: undefined });
  apply();
}

</script>

<template>
  <div class="mt-4 max-h-[75vh] overflow-auto">
    <Alert v-if="error" :message="error" type="error" class="mb-4" show-icon>
      <template #action>
        <Button size="small" @click="reload">{{ $t('sites.refresh') }}</Button>
      </template>
    </Alert>
    <section class="overflow-hidden rounded-lg border border-border bg-card">
      <form class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1.4fr_1fr_1fr_auto] border-b border-border px-4 py-4" @submit.prevent="apply()">
        <Select
          v-model:value="filter.brand_id"
          :options="brandOptions"
          :placeholder="$t('sites.brand')"
          :aria-label="$t('sites.brand')"
          class="min-w-0"
          allow-clear
          show-search
          option-filter-prop="label"
        />
        <Input
          v-model:value="filter.host"
          :placeholder="$t('sites.host')"
          :aria-label="$t('sites.host')"
          :maxlength="253"
          class="min-w-0"
          allow-clear
        />
        <Select
          v-model:value="filter.platform"
          :options="platforms"
          :placeholder="$t('sites.platform')"
          :aria-label="$t('sites.platform')"
          class="min-w-0"
          allow-clear
        />
        <Select
          v-model:value="filter.state"
          :options="states"
          :placeholder="$t('sites.state')"
          :aria-label="$t('sites.state')"
          class="min-w-0"
          allow-clear
        />
        <div class="flex items-center gap-2">
          <Button type="primary" html-type="submit"><template #icon><ListFilter class="size-4" /></template>{{ $t('sites.filter') }}</Button>
          <Button @click="reset"><template #icon><RotateCw class="size-4" /></template>{{ $t('sites.reset') }}</Button>
        </div>
      </form>
      <Table
        :columns="columns"
        :data-source="data?.items ?? []"
        :loading="loading"
        :pagination="false"
        :row-key="(record: SiteBinding) => record.id ?? record.brand_id"
        :scroll="{ x: 1065 }"
      >
        <template #bodyCell="{ column, record: rawRecord }">
          <template v-if="column.key === 'brand'">
            <span class="font-medium">{{ (rawRecord as SiteBinding).brand_name }}</span>
          </template>
          <template v-else-if="column.key === 'website'">
            {{ rawRecord.id ? platformLabel(rawRecord.platform) : '—' }}
          </template>
          <template v-else-if="column.key === 'host'">
            <span class="break-all">{{ (rawRecord as SiteBinding).host || '—' }}</span>
          </template>
          <div v-else-if="column.key === 'state'" class="flex flex-wrap gap-1">
            <Tag :color="bindingColors[(rawRecord as SiteBinding).binding_status]">
              {{ $t('sites.states.' + (rawRecord as SiteBinding).binding_status) }}
            </Tag>
            <Tag v-if="(rawRecord as SiteBinding).active_for_new_routes && (rawRecord as SiteBinding).tls_current" color="blue">{{ $t('sites.active') }}</Tag>
          </div>
          <template v-else-if="column.key === 'tls'">
            <Tag v-if="(rawRecord as SiteBinding).id" :color="tlsStatus(rawRecord as SiteBinding) === 'passed' ? 'success' : undefined">
              {{ $t('sites.checks.' + tlsStatus(rawRecord as SiteBinding)) }}
            </Tag>
            <span v-else>—</span>
          </template>
          <template v-else-if="column.key === 'checked'">
            {{ (rawRecord as SiteBinding).last_checked_at ? displayTime((rawRecord as SiteBinding).last_checked_at || '') : '—' }}
          </template>
          <div v-else-if="column.key === 'actions'" class="flex flex-wrap items-center gap-x-3">
            <Button type="link" size="small" class="!px-0" @click="emit('select', rawRecord.brand_id, rawRecord.id ?? undefined)">
              {{ $t('sites.manage') }}
            </Button>
            <Button type="link" size="small" class="!px-0" @click="emit('select', rawRecord.brand_id, rawRecord.id ?? undefined, true)">
              {{ $t('brand-seo.shortTitle') }}
            </Button>
          </div>
        </template>
      </Table>
      <CatalogPagination
        :current="criteria.page"
        :page-size="criteria.page_size"
        :total="data?.total ?? 0"
        @change="apply"
      />
    </section>
  </div>
</template>
