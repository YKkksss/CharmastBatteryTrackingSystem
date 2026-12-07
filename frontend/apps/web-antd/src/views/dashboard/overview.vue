<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { DashboardBrand } from '#/api/core/dashboard';

import { computed, ref, useTemplateRef, watch } from 'vue';
import { RouterLink } from 'vue-router';

import {
  ChevronRight,
  CircleAlert,
  CircleCheckBig,
  Inbox,
  LayoutGrid,
  List as ListIcon,
  ListFilter,
  LoaderCircle,
  RotateCw,
} from '@vben/icons';
import { useUserStore } from '@vben/stores';

import {
  Alert,
  Button,
  Card,
  Empty,
  List,
  ListItem,
  Select,
  Skeleton,
  Statistic,
  Table,
  Tag,
} from 'ant-design-vue';

import { queryAudit } from '#/api/core/audit';
import { getDashboardSummary } from '#/api/core/dashboard';
import StaffPage from '#/components/staff-page.vue';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { displayTime, useCatalogLoad } from '../catalog/catalog-state';

type Metric = 'effective' | 'failed' | 'publishing';

const allBrands = 'all';
const statisticStyle = {
  color: 'hsl(var(--foreground))',
  fontSize: '30px',
  fontWeight: 600,
  fontVariantNumeric: 'tabular-nums',
};
const user = useUserStore();
const { allowsPage } = useStaffPermissions();
const account = computed(() => user.userInfo?.userId);
const selection = ref(allBrands);
const highlighted = ref<Metric>();
const brandSection = useTemplateRef('brandSection');
const summary = useCatalogLoad(account, (_account, signal) =>
  getDashboardSummary(signal),
);
const brands = computed(() => summary.data.value?.brands ?? []);
const selected = computed(() =>
  brands.value.find((brand) => brand.id === selection.value),
);
const visibleBrands = computed(() =>
  selected.value ? [selected.value] : brands.value,
);
const brandNames = computed(
  () => new Map(brands.value.map((brand) => [brand.id, brand.internal_name])),
);
const options = computed(() => [
  { label: $t('audit.allBrands'), value: allBrands },
  ...brands.value.map((brand) => ({
    label: brand.internal_name,
    value: brand.id,
  })),
]);
const activityScope = computed(() =>
  account.value && allowsPage('page.audit')
    ? ([account.value, selection.value] as const)
    : undefined,
);
const activity = useCatalogLoad(activityScope, ([, brandId], signal) =>
  queryAudit(
    {
      brand_id: brandId === allBrands ? undefined : brandId,
      page_size: 10,
    },
    signal,
  ),
);

watch(account, () => {
  selection.value = allBrands;
  highlighted.value = undefined;
});
watch(selection, () => {
  highlighted.value = undefined;
});
watch(summary.data, (data) => {
  if (data && selection.value !== allBrands && !selected.value)
    selection.value = allBrands;
});

const metricConfig = [
  {
    key: 'effective',
    label: 'page.dashboard.effective',
    icon: CircleCheckBig,
    color: 'text-emerald-600 dark:text-emerald-400',
  },
  {
    key: 'publishing',
    label: 'catalog.publishing',
    icon: LoaderCircle,
    color: 'text-primary',
  },
  {
    key: 'failed',
    label: 'catalog.publicationFailed',
    icon: CircleAlert,
    color: 'text-red-600 dark:text-red-400',
  },
] as const;
const metrics = computed(() =>
  metricConfig.map((metric) => ({
    ...metric,
    value: visibleBrands.value.reduce(
      (count, brand) => count + brand[metric.key],
      0,
    ),
  })),
);
const columns = computed<TableColumnsType<DashboardBrand>>(() => [
  { title: $t('catalog.brand'), key: 'brand', width: '28%', align: 'center' },
  ...metricConfig.map((metric) => ({
    title: $t(metric.label),
    key: metric.key,
    width: '24%',
    align: 'center' as const,
  })),
]);
const sortedBrands = computed(() => {
  const key = highlighted.value;
  return key
    ? [...visibleBrands.value].sort((a, b) => b[key] - a[key])
    : visibleBrands.value;
});
const { rowSelection, clearSelection } = usePageRowSelection(
  () => sortedBrands.value,
);
const brandManagement = computed(() => ({
  name: 'BrandManagement',
  query: { brand: selected.value?.code },
}));
const auditQuery = computed(() => ({ brand_id: selected.value?.id }));
const batchEntry = computed(() =>
  selected.value
    ? batchList(selected.value.code)
    : { name: 'CatalogBatchesHome' },
);
const shortcuts = computed(() => ([
  {
    page: 'page.models',
    label: 'catalog.modelsMenu',
    icon: ListIcon,
    to: selected.value
      ? { name: 'CatalogModels', params: { brandKey: selected.value.code } }
      : { name: 'CatalogModelsHome' },
  },
  {
    page: 'page.files',
    label: 'files.menu',
    icon: Inbox,
    to: { name: 'FileLibrary', query: { owner_brand_id: selected.value?.id } },
  },
  {
    page: 'page.brands',
    label: 'page.brand.workspaceTitle',
    icon: LayoutGrid,
    to: brandManagement.value,
  },
] as const).filter((link) => allowsPage(link.page)));

function isMetric(value: unknown): value is Metric {
  return metricConfig.some((metric) => metric.key === value);
}

function batchList(code: string, metric?: Metric) {
  return {
    name: 'CatalogBatches',
    params: { brandKey: code },
    query: {
      publication_job_state: metric === 'effective' ? undefined : metric,
      published_state: metric === 'effective' ? metric : undefined,
    },
  };
}

function showBrands(metric: Metric) {
  highlighted.value = metric;
  brandSection.value?.scrollIntoView({ block: 'nearest' });
}

function reload() {
  summary.reload();
  activity.reload();
}
</script>

<template>
  <StaffPage>
    <header class="dashboard-banner">
      <div class="min-w-0">
        <h1 class="text-[30px] font-semibold leading-tight text-white">
          {{ $t('page.dashboard.workspace') }}
        </h1>
        <p class="mt-2 text-sm leading-relaxed text-blue-100">
          {{ $t('page.dashboard.description') }}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-3">
        <div class="flex items-center gap-2">
          <Select
            v-model:value="selection"
            :aria-label="$t('catalog.brand')"
            :disabled="!summary.data.value"
            :options="options"
            class="w-40"
            option-filter-prop="label"
            show-search
          />
          <Button
            :aria-label="$t('catalog.reload')"
            :loading="summary.loading.value || activity.loading.value"
            :title="$t('catalog.reload')"
            ghost
            @click="reload"
          >
            <template #icon><RotateCw class="size-4" /></template>
          </Button>
        </div>
        <RouterLink
          v-if="allowsPage('page.batches')"
          v-slot="{ href, navigate }"
          :to="batchEntry"
          custom
        >
          <Button :href="href" type="primary" @click="navigate"
            ><template #icon
              ><ListIcon aria-hidden="true" class="size-4"
            /></template>
            {{ $t('page.dashboard.viewBatches') }}
          </Button>
        </RouterLink>
      </div>
    </header>

    <Alert
      v-if="summary.error.value"
      :message="summary.error.value"
      class="mb-5"
      show-icon
      type="error"
    />
    <div
      v-else-if="summary.loading.value && !summary.data.value"
      class="dashboard-metrics"
    >
      <Card v-for="index in 4" :key="index">
        <Skeleton active :paragraph="{ rows: 1 }" />
      </Card>
    </div>
    <div v-if="summary.data.value" class="dashboard-metrics">
      <Card class="dashboard-metric" :body-style="{ padding: '18px 20px' }">
        <div class="flex items-start justify-between gap-2">
          <Statistic
            :title="$t('page.dashboard.brandCount')"
            :value="visibleBrands.length"
            :value-style="statisticStyle"
          />
          <span class="dashboard-icon text-primary">
            <LayoutGrid class="size-5" aria-hidden="true" />
          </span>
        </div>
        <RouterLink
          v-if="allowsPage('page.brands')"
          :to="brandManagement"
          class="dashboard-metric-action"
        >
          {{ $t('page.brand.workspaceTitle') }}
          <ChevronRight class="size-4" aria-hidden="true" />
        </RouterLink>
      </Card>
      <Card
        v-for="metric in metrics"
        :key="metric.key"
        :class="{ 'dashboard-metric-active': highlighted === metric.key }"
        :body-style="{ padding: '18px 20px' }"
        class="dashboard-metric"
      >
        <div class="flex items-start justify-between gap-2">
          <Statistic
            :title="$t(metric.label)"
            :value="metric.value"
            :value-style="statisticStyle"
          />
          <span
            class="dashboard-icon"
            :class="metric.color"
            :data-status="metric.key"
          >
            <component :is="metric.icon" class="size-5" aria-hidden="true" />
          </span>
        </div>
        <RouterLink
          v-if="selected && allowsPage('page.batches')"
          :to="batchList(selected.code, metric.key)"
          class="dashboard-metric-action"
        >
          {{ $t('page.dashboard.viewBatches') }}
          <ChevronRight class="size-4" aria-hidden="true" />
        </RouterLink>
        <Button
          v-else-if="!selected"
          :aria-label="`${$t('page.dashboard.byBrand')} · ${$t(metric.label)}`"
          :aria-pressed="highlighted === metric.key"
          type="link"
          class="dashboard-metric-action !h-auto !p-0"
          @click="showBrands(metric.key)"
          ><template #icon
            ><ListFilter aria-hidden="true" class="size-4"
          /></template>
          {{ $t('page.dashboard.byBrand') }}
        </Button>
      </Card>
    </div>

    <section ref="brandSection" class="scroll-mt-4">
      <Card class="dashboard-panel" :body-style="{ padding: 0 }">
        <template #title>
          <h2 class="text-base font-semibold">
            {{ $t('page.dashboard.brandStatus') }}
          </h2>
        </template>
        <Table
          v-if="summary.data.value"
          :columns="columns"
          :row-selection="rowSelection"
          :data-source="sortedBrands"
          :pagination="
            sortedBrands.length > 8
              ? { pageSize: 8, hideOnSinglePage: true }
              : false
          "
          :loading="summary.loading.value"
          :locale="{ emptyText: $t('page.brand.noWorkspaces') }"
          :row-key="(row: DashboardBrand) => row.id"
          class="dashboard-brand-table"
          size="middle"
          table-layout="fixed"
          @change="clearSelection"
        >
          <template #bodyCell="{ column, record }">
            <RouterLink
              v-if="column.key === 'brand' && allowsPage('page.brands')"
              :title="record.internal_name"
              :to="{ name: 'BrandManagement', query: { brand: record.code } }"
              class="block truncate font-medium text-foreground hover:text-primary"
            >
              {{ record.internal_name }}
            </RouterLink>
            <span v-else-if="column.key === 'brand'" class="block truncate font-medium">
              {{ record.internal_name }}
            </span>
            <template v-else-if="isMetric(column.key)">
              <RouterLink
                v-if="record[column.key] > 0 && allowsPage('page.batches')"
                :to="batchList(record.code, column.key)"
                :data-status="column.key"
                class="dashboard-count"
              >
                {{ record[column.key] }}
              </RouterLink>
              <span
                v-else
                :class="{ 'dashboard-count-empty': record[column.key] === 0 }"
                :data-status="column.key"
                class="dashboard-count"
              >{{ record[column.key] }}</span>
            </template>
          </template>
        </Table>
        <Skeleton v-else-if="summary.loading.value" active class="p-5" />
      </Card>
    </section>

    <div v-if="allowsPage('page.audit') || shortcuts.length" class="dashboard-lower">
      <Card
        v-if="allowsPage('page.audit')"
        class="dashboard-panel min-w-0"
        :body-style="{ padding: '4px 20px 12px' }"
      >
        <template #title>
          <h2 class="text-base font-semibold">
            {{ $t('page.dashboard.recentActivity') }}
          </h2>
        </template>
        <template #extra>
          <RouterLink
            :to="{ name: 'AuditEvents', query: auditQuery }"
            class="text-sm text-primary hover:underline"
          >
            {{ $t('page.dashboard.allActivity') }}
          </RouterLink>
        </template>
        <Alert
          v-if="activity.error.value"
          :message="activity.error.value"
          class="my-4"
          show-icon
          type="warning"
        />
        <Skeleton
          v-else-if="activity.loading.value && !activity.data.value"
          active
          class="py-4"
        />
        <Empty
          v-else-if="!activity.data.value?.items.length"
          :image="Empty.PRESENTED_IMAGE_SIMPLE"
          :description="$t('page.dashboard.noActivity')"
        />
        <List
          v-else
          :data-source="activity.data.value.items.slice(0, 6)"
          size="small"
        >
          <template #renderItem="{ item }">
            <ListItem class="!block !px-0 !py-3">
              <div class="flex min-w-0 items-center gap-2">
                <RouterLink
                  :to="{
                    name: 'AuditEvent',
                    params: { eventId: item.id },
                    query: auditQuery,
                  }"
                  class="truncate font-medium text-foreground hover:text-primary"
                >
                  {{ $t(`audit.actions.${item.action}`) }}
                </RouterLink>
                <Tag
                  v-if="
                    item.outcome === 'failure' || item.outcome === 'blocked'
                  "
                  :color="item.outcome === 'failure' ? 'error' : 'warning'"
                >
                  {{ $t(`audit.outcomes.${item.outcome}`) }}
                </Tag>
              </div>
              <div
                class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground"
              >
                <span v-if="brandNames.has(item.brand_id)">{{
                  brandNames.get(item.brand_id)
                }}</span>
                <span>{{ item.actor.name }}</span>
                <time :datetime="item.occurred_at" class="tabular-nums">{{
                  displayTime(item.occurred_at)
                }}</time>
              </div>
            </ListItem>
          </template>
        </List>
      </Card>

      <Card
        v-if="shortcuts.length"
        class="dashboard-panel min-w-0"
        :body-style="{ padding: '4px 20px 12px' }"
      >
        <template #title>
          <h2 class="text-base font-semibold">
            {{ $t('page.dashboard.shortcuts') }}
          </h2>
        </template>
        <nav :aria-label="$t('page.dashboard.shortcuts')">
          <RouterLink
            v-for="link in shortcuts"
            :key="link.label"
            :to="link.to"
            class="dashboard-shortcut"
          >
            <span class="dashboard-icon text-primary">
              <component :is="link.icon" class="size-4" aria-hidden="true" />
            </span>
            <span class="min-w-0 flex-1 truncate">{{ $t(link.label) }}</span>
            <ChevronRight
              class="size-4 text-muted-foreground"
              aria-hidden="true"
            />
          </RouterLink>
        </nav>
      </Card>
    </div>
  </StaffPage>
</template>

<style scoped>
.dashboard-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 20px;
  min-height: 132px;
  padding: 26px 28px;
  border: 1px solid #29436b;
  border-radius: 12px;
  background: linear-gradient(110deg, #15223b, #1d3966);
}

.dashboard-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
  margin-bottom: 20px;
}

.dashboard-panel,
.dashboard-metric {
  overflow: hidden;
  border-radius: 12px;
}

.dashboard-metric-active {
  border-color: hsl(var(--primary));
}

.dashboard-metric :deep(.ant-statistic-title) {
  color: hsl(var(--muted-foreground));
  font-weight: 500;
}

.dashboard-icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 9px;
  background: hsl(var(--primary) / 9%);
}

.dashboard-icon[data-status='effective'] {
  background: rgb(16 185 129 / 11%);
}

.dashboard-icon[data-status='failed'] {
  background: rgb(239 68 68 / 10%);
}

.dashboard-metric-action {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 8px;
  font-size: 14px;
  color: hsl(var(--primary));
}

.dashboard-metric-action:hover {
  text-decoration: underline;
}

.dashboard-brand-table
  :deep(.ant-table.ant-table-middle .ant-table-thead > tr > th) {
  padding-block: 10px;
  background: hsl(var(--muted));
  color: hsl(var(--foreground));
  font-weight: 500;
}

.dashboard-brand-table
  :deep(.ant-table.ant-table-middle .ant-table-tbody > tr > td) {
  padding-block: 7px;
}

.dashboard-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 34px;
  min-height: 26px;
  padding-inline: 8px;
  border-radius: 6px;
  background: hsl(var(--primary) / 9%);
  color: hsl(var(--primary));
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.dashboard-count[data-status='effective'] {
  background: rgb(16 185 129 / 11%);
  color: #087859;
}

.dashboard-count[data-status='failed'] {
  background: rgb(239 68 68 / 10%);
  color: #b91c1c;
}

.dark .dashboard-count[data-status='effective'] {
  color: #6ee7b7;
}

.dark .dashboard-count[data-status='failed'] {
  color: #fca5a5;
}

a.dashboard-count:hover {
  text-decoration: underline;
}

.dashboard-count-empty {
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-weight: 400;
}

.dashboard-lower {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  align-items: start;
  gap: 16px;
  margin-top: 20px;
}

.dashboard-shortcut {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-block: 10px;
  border-bottom: 1px solid hsl(var(--border));
  color: hsl(var(--foreground));
  font-weight: 500;
}

.dashboard-shortcut:last-child {
  border-bottom: none;
}

.dashboard-shortcut:hover {
  color: hsl(var(--primary));
}

@media (width < 1024px) {
  .dashboard-banner {
    flex-wrap: wrap;
    gap: 18px;
  }

  .dashboard-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (width < 760px) {
  .dashboard-lower {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
