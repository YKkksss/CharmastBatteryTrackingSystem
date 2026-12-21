<script lang="ts" setup>
import type { BatchReviewQuery } from '#/api/core/batch-reviews';
import type { ModelQrReview, ModelQrReviewQuery } from '#/api/core/model-qr-reviews';
import type { ScanTemplateReview } from '#/api/core/scan-template-reviews';

import { computed, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { Eraser, RotateCw, Search } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import {
  Alert,
  Button,
  Checkbox,
  Empty,
  Input,
  Select,
  Table,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { batchReviewApi } from '#/api/core/batch-reviews';
import { getBrandOptionsApi } from '#/api/core/brands';
import { modelQrReviewApi } from '#/api/core/model-qr-reviews';
import { scanTemplateReviewApi } from '#/api/core/scan-template-reviews';
import StaffPage from '#/components/staff-page.vue';
import { $t } from '#/locales';

import ManagementList from '../management-requests/index.vue';
import BatchReviewStatusTag from './batch-review-status.vue';
import { businessReviews } from './business-reviews';
import CatalogPagination from './catalog-pagination.vue';
import {
  displayTime,
  pageIn,
  pageSizeIn,
  paramText,
  useCatalogLoad,
} from './catalog-state';
import ModelQrReviewDialog from './model-qr-review-dialog.vue';
import ModelQrReviewTable from './model-qr-review-table.vue';
import ScanTemplateReviewDialog from './scan-template-review-dialog.vue';

const route = useRoute();
const router = useRouter();
const user = useUserStore();
const administrator = computed(() => user.userInfo?.roles?.includes('admin'));
const section = computed(() => route.query.section === 'mine' ? 'mine' : route.query.section === 'management' ? 'management' : 'business');
const personal = computed(() => section.value === 'mine');
const management = computed(() => section.value === 'management' || (personal.value && route.query.source !== 'business'));
function changeSection(key: string | number) {
  void router.push({ name: 'BatchReviews', query: { section: String(key) } });
}
const kindOptions = computed(() => {
  const options = [
    { label: $t('reviews.batchTab'), value: 'batch' },
    { label: $t('reviews.modelQrTab'), value: 'modelQr' },
    { label: $t('reviews.templateTab'), value: 'template' },
  ];
  if (personal.value) {
    options.unshift({ label: $t('management-requests.title'), value: 'management' });
  } else {
    options.unshift({ label: $t('reviews.allTypes'), value: 'all' });
  }
  return options;
});
const page = computed(() => pageIn(route.query.page));
const size = computed(() => pageSizeIn(route.query.page_size));
const kind = computed(() => {
  const value = route.query.kind;
  if (value === 'template' || value === 'modelQr' || value === 'batch') return value;
  return personal.value ? 'batch' : 'all';
});
const templateReviews = computed(() => kind.value === 'template');
const modelQrReviews = computed(() => kind.value === 'modelQr');
const statuses = ['pending', 'approved', 'returned', 'cancelled', 'allRecords'] as const;
type Tab = (typeof statuses)[number];
const statusOptions = computed(() =>
  statuses
    .filter((value) => value !== 'cancelled' || modelQrReviews.value || kind.value === 'all')
    .map((value) => ({ label: $t(`reviews.${value}`), value })),
);
const tab = computed<Tab>(() => {
  const value = paramText(route.query.status);
  return statusOptions.value.find((option) => option.value === value)?.value ?? 'pending';
});
const selectedReview = ref<ScanTemplateReview>();
const selectedModelQrReview = ref<ModelQrReview>();
const brand = ref<string>();
const keyword = ref('');
const mine = ref(false);
const brands = useCatalogLoad(
  computed(() => user.userInfo?.userId),
  async (_id, signal) => {
    const result = [];
    for (let current = 1; ; current += 1) {
      const data = await getBrandOptionsApi(current, signal);
      result.push(...data.items);
      if (!data.items.length || current * data.page_size >= data.total) break;
    }
    return result.sort((a, b) =>
      a.internal_name.localeCompare(b.internal_name),
    );
  },
);
const brandOptions = computed(() =>
  (brands.data.value ?? []).map(({ id, internal_name }) => ({
    label: internal_name,
    value: id,
  })),
);
const currentBrand = computed(() => {
  const id = paramText(route.query.brand_id);
  const code = paramText(route.params.brandKey);
  return id || brands.data.value?.find((item) => item.code === code)?.id;
});
watch(
  [currentBrand, () => route.query.q, () => route.query.mine],
  ([id, search, selected]) => {
    brand.value = id;
    keyword.value = paramText(search);
    mine.value = selected === '1';
  },
  { immediate: true },
);

const query = computed<BatchReviewQuery | undefined>(() =>
  management.value || route.name !== 'BatchReviews' ||
  (route.params.brandKey && brands.loading.value)
    ? undefined
    : {
        brand_id: currentBrand.value || undefined,
        mine: personal.value || route.query.mine === '1' || undefined,
        page: page.value,
        page_size: size.value,
        q: paramText(route.query.q) || undefined,
        status: tab.value === 'allRecords' || tab.value === 'cancelled' ? undefined : tab.value,
      },
);
const qrQuery = computed<ModelQrReviewQuery | undefined>(() =>
  query.value && tab.value === 'cancelled'
    ? { ...query.value, status: 'cancelled' }
    : query.value,
);
const list = useCatalogLoad(
  computed<
    | { kind: 'all'; query: ModelQrReviewQuery }
    | { kind: 'batch'; query: BatchReviewQuery }
    | undefined
  >(() => {
    if (kind.value === 'all' && qrQuery.value) return { query: qrQuery.value, kind: kind.value };
    if (kind.value === 'batch' && query.value) return { query: query.value, kind: kind.value };
    return undefined;
  }),
  async ({ query, kind }, signal) => {
    if (kind === 'all') {
      return businessReviews(query, signal, {
        batch: batchReviewApi.list,
        modelQr: modelQrReviewApi.list,
        template: scanTemplateReviewApi.list,
      });
    }
    const data = await batchReviewApi.list(query, signal);
    return {
      items: data.items.map((item) => ({ ...item, type: 'batch' as const, rowKey: item.id })),
      total: data.total,
    };
  },
);
const templates = useCatalogLoad(
  computed(() => (templateReviews.value ? query.value : undefined)),
  (query, signal) => scanTemplateReviewApi.list(query, signal),
);
const qrReviews = useCatalogLoad(
  computed(() => (modelQrReviews.value ? qrQuery.value : undefined)),
  modelQrReviewApi.list,
);
const visibleList = computed(
  () => ({ all: list, batch: list, modelQr: qrReviews, template: templates })[kind.value],
);
const searchPlaceholder = computed(
  () =>
    ({
      all: 'reviews.allFilterPlaceholder',
      batch: 'reviews.filterPlaceholder',
      modelQr: 'reviews.modelQrFilterPlaceholder',
      template: 'reviews.templateFilterPlaceholder',
    })[kind.value],
);

function changeKind(nextKind: string) {
  if (nextKind === 'management') {
    changeSection('mine');
    return;
  }
  void router.push({
    name: 'BatchReviews',
    query: {
      ...route.query,
      source: personal.value ? 'business' : undefined,
      brand_id: currentBrand.value,
      kind: nextKind === 'all' ? undefined : nextKind,
      status: tab.value === 'cancelled' && nextKind !== 'all' && nextKind !== 'modelQr'
        ? undefined
        : route.query.status,
      page: undefined,
      q: undefined,
    },
  });
}

function navigate(nextTab = tab.value, nextPage = 1, nextSize = size.value) {
  void router.push({
    name: 'BatchReviews',
    query: {
      section: section.value,
      source: route.query.source,
      brand_id: brand.value,
      kind: kind.value === 'all' ? undefined : kind.value,
      mine: mine.value ? '1' : undefined,
      page: nextPage === 1 ? undefined : String(nextPage),
      page_size: nextSize === 20 ? undefined : String(nextSize),
      q: keyword.value.trim() || undefined,
      status: nextTab === 'pending' ? undefined : nextTab,
    },
  });
}

function reset() {
  brand.value = undefined;
  keyword.value = '';
  mine.value = false;
  navigate('pending');
}
</script>

<template>
  <StaffPage>
    <header class="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="mb-1 text-2xl font-semibold">{{ $t('reviews.title') }}</h1>
        <p class="m-0 text-sm text-muted-foreground">
          {{ $t('reviews.subtitle') }}
        </p>
      </div>
      <Button v-if="!management" :loading="visibleList.loading.value" @click="visibleList.reload">
        <template #icon>
          <RotateCw aria-hidden="true" class="size-4" />
        </template>
        {{ $t('catalog.reload') }}
      </Button>
    </header>
    <Tabs :active-key="section" @change="changeSection">
      <TabPane key="business" :tab="$t('management-requests.business')" />
      <TabPane key="management" :tab="$t('management-requests.management')" />
      <TabPane key="mine" :tab="$t('management-requests.mine')" />
    </Tabs>
    <ManagementList v-if="management" :key="section" :mine="personal">
      <template v-if="personal" #source>
        <Select
          class="w-48"
          value="management"
          :aria-label="$t('reviews.reviewType')"
          :options="kindOptions"
          @change="(value) => changeKind(String(value))"
        />
      </template>
    </ManagementList>
    <template v-else>
    <Alert
      v-if="visibleList.error.value || brands.error.value"
      class="mb-3"
      :message="visibleList.error.value || brands.error.value"
      show-icon
      type="error"
    />
    <div class="overflow-hidden rounded-lg border border-border bg-card">
      <form
        class="review-filters flex flex-wrap items-center gap-3 border-b border-border p-4"
        @submit.prevent="navigate()"
      >
        <Select
          class="w-44"
          :value="kind"
          :aria-label="$t('reviews.reviewType')"
          :options="kindOptions"
          @change="(value) => changeKind(String(value))"
        />
        <Select
          class="w-32"
          :value="tab"
          :aria-label="$t('reviews.reviewStatus')"
          :options="statusOptions"
          @change="(value) => navigate(value as Tab)"
        />
        <Select
          v-model:value="brand"
          allow-clear
          class="w-36"
          :aria-label="$t('catalog.brand')"
          :loading="brands.loading.value"
          :options="brandOptions"
          :placeholder="$t('catalog.allBrands')"
        />
        <Input
          v-model:value="keyword"
          allow-clear
          class="review-search"
          :maxlength="120"
          :placeholder="$t(searchPlaceholder)"
        >
          <template #prefix>
            <Search aria-hidden="true" class="size-4" />
          </template>
        </Input>
        <div class="flex flex-wrap items-center gap-3">
          <Checkbox v-if="!personal" v-model:checked="mine">
            {{ $t('reviews.mine') }}
          </Checkbox>
          <Button html-type="submit">
            <template #icon>
              <Search aria-hidden="true" class="size-4" />
            </template>
            {{ $t('catalog.filter') }}
          </Button>
          <Button @click="reset">
            <template #icon>
              <Eraser aria-hidden="true" class="size-4" />
            </template>
            {{ $t('qr.reset') }}
          </Button>
        </div>
      </form>
      <Table
        v-if="templateReviews"
        :data-source="templates.data.value?.items ?? []"
        :loading="templates.loading.value"
        :pagination="false"
        :scroll="{ x: 800 }"
        row-key="id"
        size="middle"
      >
        <template #emptyText>
          <Empty :description="$t('reviews.empty')" />
        </template>
        <Table.Column key="name" :title="$t('reviews.templateName')">
          <template #default="{ record }">
            <div class="font-medium">
              {{
                record.is_default
                  ? $t('scan-template.defaultTemplate')
                  : record.template_name
              }}
            </div>
            <div class="text-xs text-muted-foreground">
              {{ record.brand_name }}
            </div>
          </template>
        </Table.Column>
        <Table.Column key="operation" :title="$t('reviews.kind')">
          <template #default="{ record }">
            {{
              $t(
                `reviews.templateOperation.${record.activate_on_approval ? 'contentAndActivate' : record.operation}`,
              )
            }}
          </template>
        </Table.Column>
        <Table.Column
          key="staff"
          :title="$t('reviews.submittedBy')"
          data-index="submitted_by_name"
        />
        <Table.Column key="date" :title="$t('reviews.submittedAt')">
          <template #default="{ record }">
            {{ displayTime(record.submitted_at) }}
          </template>
        </Table.Column>
        <Table.Column key="status" :title="$t('reviews.reviewStatus')">
          <template #default="{ record }">
            <Tag
              :color="
                record.status === 'approved'
                  ? 'success'
                  : record.status === 'pending'
                    ? 'processing'
                    : 'warning'
              "
            >
              {{ $t(`reviews.${record.status}`) }}
            </Tag>
          </template>
        </Table.Column>
        <Table.Column key="actions" :title="$t('reviews.actions')">
          <template #default="{ record }">
            <Button type="link" class="px-0" @click="selectedReview = record">
              {{ $t('catalog.view') }}
            </Button>
          </template>
        </Table.Column>
      </Table>
      <ModelQrReviewTable
        v-else-if="modelQrReviews"
        :administrator="Boolean(administrator)"
        :items="qrReviews.data.value?.items ?? []"
        :loading="qrReviews.loading.value"
        @view="selectedModelQrReview = $event"
      />
      <Table
        v-else
        :data-source="list.data.value?.items ?? []"
        :loading="list.loading.value"
        :pagination="false"
        :scroll="{ x: kind === 'all' ? 1050 : 800 }"
        row-key="rowKey"
        size="middle"
      >
        <template #emptyText>
          <Empty :description="$t('reviews.empty')" />
        </template>
        <Table.Column v-if="kind === 'all'" key="type" :title="$t('reviews.reviewType')">
          <template #default="{ record }">
            <Tag :color="record.type === 'batch' ? 'blue' : record.type === 'modelQr' ? 'cyan' : 'purple'">
              {{ $t(`reviews.${record.type}Tab`) }}
            </Tag>
            <div v-if="record.type === 'modelQr'" class="mt-1 text-xs text-muted-foreground">
              {{ $t(`reviews.modelQrOperation.${record.review_kind}`) }}
            </div>
            <div v-if="record.type === 'template'" class="mt-1 text-xs text-muted-foreground">
              {{ $t(`reviews.templateOperation.${record.activate_on_approval ? 'contentAndActivate' : record.operation}`) }}
            </div>
          </template>
        </Table.Column>
        <Table.Column key="batch" :title="$t(kind === 'all' ? 'reviews.subject' : 'catalog.batchCode')">
          <template #default="{ record }">
            <template v-if="record.type === 'modelQr'">
              <div class="font-medium">{{ record.model_name }}</div>
              <div class="break-all">{{ record.qr_name }}</div>
              <div class="text-xs text-muted-foreground">
                {{ record.brand_name }} · {{ record.token.slice(0, 8) }}
              </div>
            </template>
            <template v-else-if="record.type === 'template'">
              <div class="font-medium">
                {{ record.is_default ? $t('scan-template.defaultTemplate') : record.template_name }}
              </div>
              <div class="text-xs text-muted-foreground">{{ record.brand_name }}</div>
            </template>
            <template v-else>
              <div class="font-medium">{{ record.identity.batch_code }}</div>
              <div class="text-xs text-muted-foreground">
                {{
                  [
                    record.identity.brand_name,
                    record.identity.model,
                    record.identity.color,
                  ]
                    .filter(Boolean)
                    .join(' · ')
                }}
              </div>
            </template>
          </template>
        </Table.Column>
        <Table.Column key="staff" :title="$t('reviews.submittedBy')">
          <template #default="{ record }">
            {{ record.type === 'template' ? record.submitted_by_name : record.submitted_name }}
          </template>
        </Table.Column>
        <Table.Column key="date" :title="$t('reviews.submittedAt')">
          <template #default="{ record }">
            {{ displayTime(record.submitted_at) }}
          </template>
        </Table.Column>
        <Table.Column key="status" :title="$t('reviews.reviewStatus')">
          <template #default="{ record }">
            <BatchReviewStatusTag :review="record" />
            <div
              v-if="administrator && record.status === 'pending'"
              class="mt-1 text-xs text-muted-foreground"
            >
              {{
                $t(
                  record.can_decide
                    ? 'reviews.canDecide'
                    : 'reviews.cannotProcess',
                )
              }}
            </div>
          </template>
        </Table.Column>
        <Table.Column key="publish" :title="$t('reviews.publicationStatus')">
          <template #default="{ record }">
            <BatchReviewStatusTag v-if="record.type === 'batch'" :review="record" publication />
            <span v-else>{{ record.publication_status ? $t(`reviews.${record.publication_status}`) : '—' }}</span>
          </template>
        </Table.Column>
        <Table.Column key="actions" :title="$t('reviews.actions')">
          <template #default="{ record }">
            <Button v-if="record.type === 'modelQr'" type="link" class="px-0" @click="selectedModelQrReview = record">
              {{ $t('catalog.view') }}
            </Button>
            <Button v-else-if="record.type === 'template'" type="link" class="px-0" @click="selectedReview = record">
              {{ $t('catalog.view') }}
            </Button>
            <RouterLink
              v-else
              :to="{
                name: 'BatchReview',
                params: { reviewId: record.id },
                query: route.query,
              }"
              class="text-primary hover:underline"
              >{{ $t('catalog.view') }}</RouterLink>
          </template>
        </Table.Column>
      </Table>
      <CatalogPagination
        :current="page"
        :page-size="size"
        :total="visibleList.data.value?.total ?? 0"
        @change="(nextPage, nextSize) => navigate(tab, nextPage, nextSize)"
      />
    </div>
    <ScanTemplateReviewDialog
      v-if="selectedReview"
      :review="selectedReview"
      @close="selectedReview = undefined"
      @updated="visibleList.reload"
    />
    <ModelQrReviewDialog
      v-if="selectedModelQrReview"
      :review-id="selectedModelQrReview.id"
      :listed-status="selectedModelQrReview.status"
      @close="selectedModelQrReview = undefined"
      @updated="visibleList.reload"
    />
    </template>
  </StaffPage>
</template>

<style scoped>
.review-search {
  flex: 1 1 14rem;
  min-width: min(100%, 14rem);
}

@media (max-width: 640px) {
  .review-filters > .ant-select {
    flex: 1 1 100%;
  }

  .review-filters > .ant-select:nth-child(-n + 2) {
    flex-basis: calc(50% - 0.375rem);
    min-width: 0;
  }
}
</style>
