<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type {
  Coverage,
  Dimension,
  EntrySource,
  OptionKind,
  VisitFilters,
  VisitItem,
} from '#/api/core/analytics';

import { computed, reactive, ref, watch } from 'vue';
import { RouterLink, useRoute, useRouter } from 'vue-router';

import { useMediaQuery } from '@vueuse/core';
import {
  Alert,
  Button,
  DatePicker,
  Dropdown,
  Empty,
  Menu,
  MenuItem,
  message,
  Segmented,
  Select,
  Space,
  Spin,
  Table,
  Tag,
} from 'ant-design-vue';

import { analyticsApi, dimensions } from '#/api/core/analytics';
import { getApiMessage } from '#/api/request';
import StaffPage from '#/components/staff-page.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import { paramText, useCatalogBrand, useCatalogLoad } from '../catalog/catalog-state';
import FilterSelect from './filter-select.vue';
import SettingsDialog from './settings-dialog.vue';
import {
  collectionStatus,
  defaultRange,
  dimensionLabel,
  rangeDays,
  selectedRange,
  shiftDate,
  statisticsTime,
  validRange,
} from './statistics-format';
import Trend from './trend.vue';
import VisitDetails from './visit-details.vue';

const { RangePicker } = DatePicker;
const route = useRoute();
const router = useRouter();
const { allowsPage } = useStaffPermissions();
const context = useCatalogBrand('CatalogAnalytics', {
  allowAllBrands: true,
  preferSavedBrand: true,
});
const showPolicy = ref(false);
const exporting = ref(false);
const page = ref(1);
const pageSize = ref(20);
const detailPage = ref(1);
const detailSize = ref(20);
const view = ref('details');
const compact = useMediaQuery('(max-width: 1040px)');
const viewOptions = computed(() => [
  { label: $t('analytics.details'), value: 'details' },
  { label: $t('analytics.summary'), value: 'summary' },
]);
const dateOptions = computed(() => [
  ...rangeDays.map((days) => ({
    label: days === 1 ? $t('analytics.today') : $t('analytics.recent', { days }),
    value: days,
  })),
  { label: $t('analytics.custom'), value: 'custom' },
]);
const filterIssue = ref('');
const sourceValues = ['qr', 'direct', 'unknown'] as const;
const entityFields = {
  model: 'model_id',
  batch: 'batch_id',
  qr: 'qr_key',
  region: 'region',
  language: 'language',
  browser: 'browser',
  device: 'device',
} as const;
const optionKinds = Object.keys(entityFields) as OptionKind[];
const coverageColor: Record<Coverage, string> = {
  complete: 'success',
  not_collected: 'default',
  partial: 'warning',
};

function fromLocation() {
  const query = route.query;
  const defaults = defaultRange();
  const from = paramText(query.from);
  const to = paramText(query.to);
  const group = paramText(query.group) as Dimension;
  const source = paramText(query.source) as EntrySource;
  const filters = {
    group_by: dimensions.includes(group) ? group : 'source',
    source: sourceValues.includes(source) ? source : undefined,
  } as Partial<Record<(typeof entityFields)[OptionKind], string>> &
    Pick<VisitFilters, 'group_by' | 'source'>;
  for (const field of Object.values(entityFields))
    filters[field] = paramText(query[field]) || undefined;
  const range: [string, string] = from && to && validRange(from, to) ? [from, to] : defaults;
  return { ...filters, range };
}

const filter = reactive({
  ...fromLocation(),
  brand_id: undefined as string | undefined,
});
const period = ref(selectedRange(filter.range));
const invalidBrand = computed(() => {
  const key = paramText(route.query.brand);
  return Boolean(key && key !== 'all' && context.brands.value && !context.brand.value);
});

watch(
  [() => route.query, context.brand],
  () => {
    page.value = 1;
    detailPage.value = 1;
    filterIssue.value = '';
    Object.assign(filter, fromLocation(), {
      brand_id: context.brand.value?.id,
    });
    period.value = selectedRange(filter.range);
  },
  { immediate: true },
);

const filters = computed<undefined | VisitFilters>(() => {
  if (!context.brands.value || invalidBrand.value) return undefined;
  const {
    range: [start, end],
    ...conditions
  } = fromLocation();
  return {
    ...conditions,
    brand_id: context.brand.value?.id,
    from_date: start,
    to_date: shiftDate(end, 1),
  };
});
const criteria = computed(
  () =>
    filters.value && {
      ...filters.value,
      page: page.value,
      page_size: pageSize.value,
    },
);
const {
  data,
  error,
  loading,
  reload: reloadReport,
} = useCatalogLoad(criteria, analyticsApi.report);
const {
  data: details,
  error: detailsError,
  loading: loadingDetails,
  reload: reloadDetails,
} = useCatalogLoad(
  computed(() =>
    filters.value && view.value === 'details'
      ? {
          ...filters.value,
          page: detailPage.value,
          page_size: detailSize.value,
        }
      : undefined,
  ),
  analyticsApi.details,
);
const {
  data: settings,
  error: settingsError,
  reload: reloadSettings,
} = useCatalogLoad(
  computed(() => (route.name === 'CatalogAnalyticsHome' ? route.fullPath : undefined)),
  (_active, signal) => analyticsApi.settings(signal),
);
const notice = computed(() => {
  if (!settings.value) return undefined;
  if (!settings.value.collecting) return collectionStatus(settings.value);
  if (!data.value?.enabled_at) return 'pending';
  return undefined;
});

function reload() {
  reloadReport();
  reloadDetails();
  reloadSettings();
}

const dimensionOptions = computed(() =>
  dimensions.map((value) => ({
    label: $t('analytics.dimensions.' + value),
    value,
  })),
);
const sourceOptions = computed(() =>
  sourceValues.map((value) => ({
    label: $t('analytics.sources.' + value),
    value,
  })),
);
const columns = computed<TableColumnsType<VisitItem>>(() => [
  { title: $t('analytics.group'), key: 'group' },
  { title: 'PV', dataIndex: 'pv', key: 'pv', align: 'right', width: 130 },
  {
    title: $t('analytics.uv'),
    dataIndex: 'uv',
    key: 'uv',
    align: 'right',
    width: 160,
  },
  { title: $t('analytics.coverage'), key: 'coverage', width: 135 },
]);
const scope = computed(() => {
  const [from, to] = filter.range;
  const range = validRange(from, to) ? filter.range : defaultRange();
  return {
    brand_id: filter.brand_id,
    model_id: filter.model_id,
    from_date: range[0],
    to_date: shiftDate(range[1], 1),
  };
});
const optionScope = computed(() => ({ ...scope.value, model_id: undefined }));

function setBrand(value: unknown) {
  filter.brand_id = typeof value === 'string' ? value : undefined;
  filter.model_id = undefined;
  filter.batch_id = undefined;
  filter.qr_key = undefined;
}

function setPeriod(value: unknown) {
  if (value === 'custom') {
    period.value = value;
  } else if (typeof value === 'number') {
    period.value = value;
    filter.range = defaultRange(value);
    apply();
  }
}

function apply() {
  const [start, end] = filter.range;
  if (!validRange(start, end)) {
    filterIssue.value = $t('analytics.rangeLimit');
    return;
  }
  filterIssue.value = '';
  const brand = context.brands.value?.find((item) => item.id === filter.brand_id);
  const query = {
    brand: brand?.code ?? 'all',
    from: start,
    to: end,
    group: filter.group_by,
    source: filter.source,
    ...Object.fromEntries(Object.values(entityFields).map((field) => [field, filter[field]])),
  };
  if (router.resolve({ query }).fullPath === route.fullPath) {
    page.value = 1;
    detailPage.value = 1;
    period.value = selectedRange(filter.range);
    reload();
  } else {
    void router.replace({ query });
  }
}

function reset() {
  const brand = filter.brand_id;
  setBrand(brand);
  for (const field of Object.values(entityFields)) filter[field] = undefined;
  filter.group_by = 'source';
  filter.range = defaultRange();
  filter.source = undefined;
  apply();
}

function changePage(next: number, size: number) {
  page.value = next;
  pageSize.value = size;
}

function changeDetailPage(next: number, size: number) {
  detailPage.value = next;
  detailSize.value = size;
}

function groupLabel(item: VisitItem) {
  if (filters.value?.group_by === 'source')
    return $t('analytics.sources.' + (item.key ?? 'unknown'));
  if (item.key === 'unknown') return $t('analytics.unknown');
  const kind = filters.value?.group_by;
  if (kind && ['browser', 'device', 'region'].includes(kind) && item.key)
    return dimensionLabel(kind, item.key);
  return item.label ?? $t('analytics.unassigned');
}

async function download(format: 'csv' | 'xlsx') {
  const filterSnapshot = filters.value;
  if (!filterSnapshot || exporting.value) return;
  exporting.value = true;
  try {
    const blob = await analyticsApi.export(filterSnapshot, format);
    const href = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = href;
    anchor.download =
      ['visit-statistics', filterSnapshot.from_date, shiftDate(filterSnapshot.to_date, -1)].join(
        '-',
      ) +
      '.' +
      format;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(href), 1000);
  } catch (reason) {
    const body = (reason as { response?: { data?: unknown } })?.response?.data;
    let detail = getApiMessage(reason, $t('analytics.exportFailed'));
    if (body instanceof Blob && body.type.includes('json')) {
      const payload = await body
        .text()
        .then((value) => JSON.parse(value) as { message?: string })
        .catch(() => undefined);
      detail = payload?.message || detail;
    }
    void message.error(detail);
  } finally {
    exporting.value = false;
  }
}
</script>

<template>
  <StaffPage>
    <header class="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-2xl font-semibold">{{ $t('analytics.title') }}</h1>
        <p class="mt-1 text-sm text-muted-foreground">
          {{ $t('analytics.intro') }}
        </p>
      </div>
      <Space wrap>
        <Button @click="showPolicy = true">{{ $t('analytics.policy') }}</Button>
        <Dropdown :disabled="!data" :trigger="['click']">
          <Button :loading="exporting" type="primary">
            {{ $t('analytics.export') }}
          </Button>
          <template #overlay>
            <Menu>
              <MenuItem key="csv" @click="download('csv')">CSV</MenuItem>
              <MenuItem key="xlsx" @click="download('xlsx')">XLSX</MenuItem>
            </Menu>
          </template>
        </Dropdown>
      </Space>
    </header>

    <Alert
      v-if="error || context.brandError.value || invalidBrand || filterIssue || settingsError"
      :message="
        error ||
        context.brandError.value ||
        filterIssue ||
        settingsError ||
        $t('catalog.brandMissing')
      "
      class="mb-4"
      show-icon
      type="error"
    />

    <section class="mb-4 space-y-3 rounded-lg border border-border bg-card p-4">
      <div class="flex flex-wrap items-center gap-3">
        <Select
          v-if="compact"
          :aria-label="$t('analytics.dateRange')"
          :options="dateOptions"
          :value="period"
          class="min-w-32"
          @change="setPeriod"
        />
        <Segmented
          v-else
          :aria-label="$t('analytics.dateRange')"
          :options="dateOptions"
          :value="period"
          @change="setPeriod"
        />
        <span v-if="period !== 'custom'" class="text-sm tabular-nums text-muted-foreground">
          {{ filter.range[0] }}<template v-if="period !== 1"> ~ {{ filter.range[1] }}</template>
        </span>
        <div v-else-if="compact" class="grid w-full grid-cols-1 gap-2 min-[390px]:grid-cols-2">
          <DatePicker
            v-model:value="filter.range[0]"
            :aria-label="$t('analytics.startDate')"
            :allow-clear="false"
            value-format="YYYY-MM-DD"
          />
          <DatePicker
            v-model:value="filter.range[1]"
            :aria-label="$t('analytics.endDate')"
            :allow-clear="false"
            value-format="YYYY-MM-DD"
          />
        </div>
        <RangePicker
          v-else
          v-model:value="filter.range"
          :allow-clear="false"
          :aria-label="$t('analytics.dateRange')"
          value-format="YYYY-MM-DD"
        />
      </div>
      <form
        class="grid grid-cols-2 items-start gap-3 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5"
        @submit.prevent="apply"
      >
        <Select
          :aria-label="$t('analytics.dimensions.brand')"
          :options="context.brandOptions.value"
          :placeholder="$t('analytics.allBrands')"
          :value="filter.brand_id"
          allow-clear
          option-filter-prop="label"
          show-search
          @change="setBrand"
        />
        <FilterSelect
          v-model:value="filter.model_id"
          kind="model"
          :dropdown-match-select-width="false"
          :scope="optionScope"
          @change="
            filter.batch_id = undefined;
            filter.qr_key = undefined;
          "
        />
        <FilterSelect
          v-for="kind in optionKinds.filter((key) => key !== 'model')"
          :key="kind"
          v-model:value="filter[entityFields[kind]]"
          :kind="kind"
          :scope="scope"
        />
        <Select
          v-model:value="filter.source"
          :aria-label="$t('analytics.dimensions.source')"
          :options="sourceOptions"
          :placeholder="$t('analytics.dimensions.source')"
          allow-clear
        />
        <Space wrap>
          <Button html-type="submit" type="primary">
            {{ $t('analytics.apply') }}
          </Button>
          <Button type="text" @click="reset">
            {{ $t('analytics.reset') }}
          </Button>
        </Space>
      </form>
    </section>

    <Spin :spinning="loading || context.brandLoading.value">
      <div v-if="data">
        <Alert
          v-if="notice"
          :message="$t(`analytics.${notice}`)"
          class="mb-4"
          show-icon
          :type="notice === 'unconfigured' ? 'warning' : 'info'"
        >
          <template #description>
            {{ $t(`analytics.${notice}Hint`) }}
            <RouterLink
              v-if="settings?.can_edit && allowsPage('page.settings')"
              class="text-primary"
              to="/manage/settings?section=analytics"
              >{{ $t('analytics.settings') }}</RouterLink
            >
          </template>
        </Alert>
        <Alert
          v-else-if="data.coverage !== 'complete'"
          :message="$t(`analytics.status.${data.coverage}`)"
          :description="$t('analytics.coverageHint')"
          class="mb-4"
          show-icon
          type="info"
        />

        <section class="mb-4 rounded-lg border border-border bg-card px-4 py-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 class="text-lg font-semibold">{{ $t('analytics.trend') }}</h2>
              <p class="mt-1 text-sm text-muted-foreground">
                {{ $t('analytics.timezone') }} {{ data.timezone }}
                <span v-if="data.enabled_at">
                  · {{ $t('analytics.enabledAt') }} {{ statisticsTime(data.enabled_at) }}</span
                >
                <span v-if="data.processed_through_at">
                  · {{ $t('analytics.processedAt') }}
                  {{ statisticsTime(data.processed_through_at) }}</span
                >
              </p>
            </div>
            <div class="flex flex-wrap items-center gap-5 tabular-nums">
              <span class="inline-flex items-center gap-2">
                <span class="w-4 border-t-[3px] border-[#1677ff]"></span>
                PV <strong class="text-xl">{{ data.totals.pv ?? '—' }}</strong>
              </span>
              <span class="inline-flex items-center gap-2">
                <span class="w-4 border-t-2 border-dashed border-[#14836e]"></span>
                {{ $t('analytics.uv') }}
                <strong class="text-xl">{{ data.totals.uv ?? '—' }}</strong>
              </span>
            </div>
          </div>
          <Trend v-if="data.trend.some((item) => item.pv !== null)" :points="data.trend" />
          <Empty v-else class="py-8" :description="$t('analytics.noCollectedData')" />
          <p
            v-if="data.totals.pv === 0 && data.coverage === 'complete'"
            class="text-sm text-muted-foreground"
          >
            {{ $t('analytics.noVisits') }}
          </p>
        </section>

        <section class="overflow-hidden rounded-lg border border-border bg-card">
          <header
            class="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3"
          >
            <Segmented v-model:value="view" :options="viewOptions" />
            <span
              v-if="view === 'details' && details?.started_at"
              class="text-sm text-muted-foreground"
            >
              {{
                $t('analytics.detailStart', {
                  time: statisticsTime(details.started_at),
                })
              }}
            </span>
            <Select
              v-if="view === 'summary'"
              v-model:value="filter.group_by"
              :aria-label="$t('analytics.group')"
              :options="dimensionOptions"
              class="w-40"
              @change="apply"
            />
          </header>
          <Spin v-if="view === 'details'" :spinning="loadingDetails">
            <div class="min-h-32">
              <Alert
                v-if="detailsError"
                :message="detailsError"
                class="m-4"
                show-icon
                type="error"
              />
              <template v-else-if="details">
                <VisitDetails :data="details" />
                <CatalogPagination
                  v-if="details.total"
                  :current="details.page"
                  :page-size="details.page_size"
                  :total="details.total"
                  @change="changeDetailPage"
                />
              </template>
            </div>
          </Spin>
          <Table
            v-else
            :columns="columns"
            :data-source="data.items"
            :pagination="false"
            :row-key="(record: VisitItem) => record.key ?? ''"
            :scroll="{ x: 600 }"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'group'">
                {{ groupLabel(record as VisitItem) }}
              </template>
              <template v-else-if="column.key === 'coverage'">
                <Tag
                  :color="coverageColor[(record as VisitItem).coverage]"
                  :title="record.reason ? $t(`analytics.reasons.${record.reason}`) : undefined"
                >
                  {{ $t(`analytics.status.${record.coverage}`) }}
                </Tag>
              </template>
              <template v-else>
                {{ record[column.key as 'pv' | 'uv'] ?? '—' }}
              </template>
            </template>
          </Table>
          <CatalogPagination
            v-if="view === 'summary' && data.total"
            :current="page"
            :page-size="pageSize"
            :total="data.total"
            @change="changePage"
          />
        </section>
      </div>
    </Spin>
    <footer class="mt-4 text-end text-xs text-muted-foreground">
      <a href="https://db-ip.com" target="_blank" rel="noreferrer"> IP Geolocation by DB-IP </a>
    </footer>
    <SettingsDialog v-model:open="showPolicy" @saved="reload" />
  </StaffPage>
</template>
