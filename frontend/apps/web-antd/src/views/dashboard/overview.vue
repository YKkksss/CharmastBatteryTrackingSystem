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
import { $t } from '#/locales';

import { displayTime, useCatalogLoad } from '../catalog/catalog-state';

type Metric = 'effective' | 'failed' | 'publishing';

const allBrands = 'all';
const statisticStyle = {
  color: 'hsl(var(--foreground))',
  fontSize: '28px',
  fontWeight: 600,
};
const user = useUserStore();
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
  account.value ? ([account.value, selection.value] as const) : undefined,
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
  { title: $t('catalog.brand'), key: 'brand', ellipsis: true },
  ...metricConfig.map((metric) => ({
    title: $t(metric.label),
    key: metric.key,
    width: 100,
    align: 'right' as const,
  })),
]);
const sortedBrands = computed(() => {
  const key = highlighted.value;
  return key
    ? [...visibleBrands.value].sort((a, b) => b[key] - a[key])
    : visibleBrands.value;
});
const brandManagement = computed(() => ({
  name: 'BrandManagement',
  query: { brand: selected.value?.code },
}));
const auditQuery = computed(() => ({ brand_id: selected.value?.id }));
const shortcuts = computed(() => [
  {
    label: 'catalog.batches',
    icon: ListIcon,
    to: selected.value
      ? batchList(selected.value.code)
      : { name: 'CatalogBatchesHome' },
  },
  {
    label: 'files.menu',
    icon: Inbox,
    to: { name: 'FileLibrary', query: { owner_brand_id: selected.value?.id } },
  },
]);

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
  brandSection.value?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function reload() {
  summary.reload();
  activity.reload();
}
</script>

<template>
  <StaffPage>
    <header class="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-[26px] font-semibold leading-tight">
          {{ $t('page.dashboard.workspace') }}
        </h1>
        <p class="mt-2 text-sm text-muted-foreground">
          {{ $t('page.dashboard.description') }}
        </p>
      </div>
      <div class="flex items-center gap-2">
        <Select
          v-model:value="selection"
          :aria-label="$t('catalog.brand')"
          :disabled="!summary.data.value"
          :options="options"
          class="w-44"
          option-filter-prop="label"
          show-search
        />
        <Button
          :loading="summary.loading.value || activity.loading.value"
          @click="reload"
        >
          <template #icon><RotateCw class="size-4" /></template>
          {{ $t('catalog.reload') }}
        </Button>
      </div>
    </header>

    <Alert
      v-if="summary.error.value"
      :message="summary.error.value"
      class="mb-4"
      show-icon
      type="error"
    />
    <div
      v-else-if="summary.loading.value && !summary.data.value"
      class="mb-5 grid grid-cols-4 gap-4"
    >
      <Card v-for="index in 4" :key="index"
        ><Skeleton active :paragraph="{ rows: 1 }"
      /></Card>
    </div>
    <div
      v-if="summary.data.value"
      class="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4"
    >
      <Card size="small" :body-style="{ padding: '18px 20px 14px' }">
        <div class="flex items-start justify-between gap-2">
          <Statistic
            :title="$t('page.dashboard.brandCount')"
            :value="visibleBrands.length"
            :value-style="statisticStyle"
          />
          <LayoutGrid
            class="mt-1 size-5 shrink-0 text-primary"
            aria-hidden="true"
          />
        </div>
        <RouterLink
          :to="brandManagement"
          class="mt-2 inline-flex items-center gap-1 text-sm text-primary hover:underline"
        >
          {{ $t('page.brand.workspaceTitle') }}
          <ChevronRight class="size-4" aria-hidden="true" />
        </RouterLink>
      </Card>
      <Card
        v-for="metric in metrics"
        :key="metric.key"
        size="small"
        :body-style="{ padding: '18px 20px 14px' }"
      >
        <div class="flex items-start justify-between gap-2">
          <Statistic
            :title="$t(metric.label)"
            :value="metric.value"
            :value-style="statisticStyle"
          />
          <component
            :is="metric.icon"
            :class="metric.color"
            class="mt-1 size-5 shrink-0"
            aria-hidden="true"
          />
        </div>
        <RouterLink
          v-if="selected"
          :to="batchList(selected.code, metric.key)"
          class="mt-2 inline-flex items-center gap-1 text-sm text-primary hover:underline"
        >
          {{ $t('page.dashboard.viewBatches') }}
          <ChevronRight class="size-4" aria-hidden="true" />
        </RouterLink>
        <Button
          v-else
          type="link"
          class="mt-2 !h-auto !p-0"
          @click="showBrands(metric.key)"
        >
          {{ $t('page.dashboard.byBrand') }}
          <ChevronRight class="size-4" aria-hidden="true" />
        </Button>
      </Card>
    </div>

    <div
      class="grid items-start gap-4 xl:grid-cols-[minmax(0,1.12fr)_minmax(0,1fr)]"
    >
      <section ref="brandSection" class="min-w-0 scroll-mt-4">
        <Card
          :title="$t('page.dashboard.brandStatus')"
          class="overflow-hidden"
          size="small"
          :body-style="{ padding: 0 }"
        >
          <Table
            v-if="summary.data.value"
            :columns="columns"
            :data-source="sortedBrands"
            :pagination="
              sortedBrands.length > 8
                ? { pageSize: 8, hideOnSinglePage: true }
                : false
            "
            :loading="summary.loading.value"
            :locale="{ emptyText: $t('page.brand.noWorkspaces') }"
            :row-key="(row: DashboardBrand) => row.id"
            size="middle"
          >
            <template #bodyCell="{ column, record }">
              <RouterLink
                v-if="column.key === 'brand'"
                :to="{ name: 'BrandManagement', query: { brand: record.code } }"
                class="font-medium text-foreground hover:text-primary"
                >{{ record.internal_name }}</RouterLink
              >
              <template v-else-if="isMetric(column.key)">
                <RouterLink
                  v-if="record[column.key] > 0"
                  :to="batchList(record.code, column.key)"
                  :class="column.key === highlighted ? 'font-semibold' : ''"
                  class="text-primary tabular-nums hover:underline"
                  >{{ record[column.key] }}</RouterLink
                >
                <span v-else class="text-muted-foreground tabular-nums">0</span>
              </template>
            </template>
          </Table>
          <Skeleton v-else-if="summary.loading.value" active class="p-4" />
        </Card>
      </section>

      <Card
        :title="$t('page.dashboard.recentActivity')"
        size="small"
        class="min-w-0"
      >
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
          show-icon
          type="warning"
        />
        <Skeleton
          v-else-if="activity.loading.value && !activity.data.value"
          active
        />
        <Empty
          v-else-if="!activity.data.value?.items.length"
          :description="$t('page.dashboard.noActivity')"
        />
        <List
          v-else
          :data-source="activity.data.value.items.slice(0, 6)"
          size="small"
        >
          <template #renderItem="{ item }">
            <ListItem class="!justify-between gap-2 !px-0">
              <div class="min-w-0">
                <RouterLink
                  :to="{
                    name: 'AuditEvent',
                    params: { eventId: item.id },
                    query: auditQuery,
                  }"
                  class="block truncate font-medium text-foreground hover:text-primary"
                  >{{ $t(`audit.actions.${item.action}`) }}</RouterLink
                >
                <p class="mt-1 truncate text-xs text-muted-foreground">
                  {{ brandNames.get(item.brand_id) || item.actor.name }}
                  <template v-if="brandNames.has(item.brand_id)">
                    · {{ item.actor.name }}</template
                  >
                </p>
              </div>
              <div class="flex shrink-0 items-center gap-2">
                <Tag
                  v-if="
                    item.outcome === 'failure' || item.outcome === 'blocked'
                  "
                  :color="item.outcome === 'failure' ? 'error' : 'warning'"
                >
                  {{ $t(`audit.outcomes.${item.outcome}`) }}
                </Tag>
                <time
                  :datetime="item.occurred_at"
                  class="text-xs text-muted-foreground tabular-nums"
                  >{{ displayTime(item.occurred_at) }}</time
                >
              </div>
            </ListItem>
          </template>
        </List>
      </Card>
    </div>

    <section class="mt-4">
      <Card :title="$t('page.dashboard.shortcuts')" size="small">
        <div class="flex flex-wrap gap-x-6 gap-y-3">
          <RouterLink
            v-for="link in shortcuts"
            :key="link.label"
            :to="link.to"
            class="inline-flex items-center gap-2 text-sm text-foreground hover:text-primary"
          >
            <component
              :is="link.icon"
              class="size-4 text-primary"
              aria-hidden="true"
            />
            {{ $t(link.label) }}
            <ChevronRight
              class="size-4 text-muted-foreground"
              aria-hidden="true"
            />
          </RouterLink>
        </div>
      </Card>
    </section>
  </StaffPage>
</template>
