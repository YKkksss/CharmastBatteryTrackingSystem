<script lang="ts" setup>
import type {
  BatchReviewQuery,
  BatchReviewStatus,
} from '#/api/core/batch-reviews';
import type { ModelQrReview } from '#/api/core/model-qr-reviews';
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

import BatchReviewStatusTag from './batch-review-status.vue';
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
const statuses = ['pending', 'approved', 'returned', 'allRecords'] as const;
type Tab = (typeof statuses)[number];
const tab = computed<Tab>(() => {
  const value = paramText(route.query.status) as Tab;
  return statuses.includes(value) ? value : 'pending';
});
const page = computed(() => pageIn(route.query.page));
const size = computed(() => pageSizeIn(route.query.page_size));
const kind = computed(() => {
  const value = route.query.kind;
  return value === 'template' || value === 'modelQr' ? value : 'batch';
});
const templateReviews = computed(() => kind.value === 'template');
const modelQrReviews = computed(() => kind.value === 'modelQr');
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
  route.name !== 'BatchReviews' ||
  (route.params.brandKey && brands.loading.value)
    ? undefined
    : {
        brand_id: currentBrand.value || undefined,
        mine: route.query.mine === '1' || undefined,
        page: page.value,
        page_size: size.value,
        q: paramText(route.query.q) || undefined,
        status:
          tab.value === 'allRecords'
            ? undefined
            : (tab.value as BatchReviewStatus),
      },
);
const list = useCatalogLoad(
  computed(() => (kind.value === 'batch' ? query.value : undefined)),
  (query, signal) => batchReviewApi.list(query, signal),
);
const templates = useCatalogLoad(
  computed(() => (templateReviews.value ? query.value : undefined)),
  (query, signal) => scanTemplateReviewApi.list(query, signal),
);
const qrReviews = useCatalogLoad(
  computed(() => (modelQrReviews.value ? query.value : undefined)),
  modelQrReviewApi.list,
);
const visibleList = computed(
  () => ({ batch: list, modelQr: qrReviews, template: templates })[kind.value],
);
const searchPlaceholder = computed(
  () =>
    ({
      batch: 'reviews.filterPlaceholder',
      modelQr: 'reviews.modelQrFilterPlaceholder',
      template: 'reviews.templateFilterPlaceholder',
    })[kind.value],
);

function changeKind(nextKind: number | string) {
  void router.push({
    name: 'BatchReviews',
    query: {
      ...route.query,
      brand_id: currentBrand.value,
      kind: nextKind === 'batch' ? undefined : nextKind,
      page: undefined,
      q: undefined,
    },
  });
}

function navigate(nextTab = tab.value, nextPage = 1, nextSize = size.value) {
  void router.push({
    name: 'BatchReviews',
    query: {
      brand_id: brand.value,
      kind: kind.value === 'batch' ? undefined : kind.value,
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
  navigate();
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
      <Button :loading="visibleList.loading.value" @click="visibleList.reload">
        <template #icon>
          <RotateCw aria-hidden="true" class="size-4" />
        </template>
        {{ $t('catalog.reload') }}
      </Button>
    </header>
    <Alert
      v-if="visibleList.error.value || brands.error.value"
      class="mb-3"
      :message="visibleList.error.value || brands.error.value"
      show-icon
      type="error"
    />
    <div class="overflow-hidden rounded-lg border border-border bg-card">
      <Tabs :active-key="kind" class="review-status-tabs" @change="changeKind">
        <TabPane key="batch" :tab="$t('reviews.batchTab')" />
        <TabPane key="modelQr" :tab="$t('reviews.modelQrTab')" />
        <TabPane key="template" :tab="$t('reviews.templateTab')" />
      </Tabs>
      <Tabs
        :active-key="tab"
        class="review-status-tabs"
        @change="(value) => navigate(value as Tab)"
      >
        <TabPane
          v-for="status in statuses"
          :key="status"
          :tab="$t(`reviews.${status}`)"
        />
      </Tabs>
      <form
        class="flex flex-wrap items-center gap-2 px-4 pb-4"
        @submit.prevent="navigate()"
      >
        <Select
          v-model:value="brand"
          allow-clear
          class="w-40"
          :aria-label="$t('catalog.brand')"
          :loading="brands.loading.value"
          :options="brandOptions"
          :placeholder="$t('catalog.allBrands')"
        />
        <Input
          v-model:value="keyword"
          allow-clear
          class="w-full sm:w-64"
          :maxlength="120"
          :placeholder="$t(searchPlaceholder)"
        >
          <template #prefix>
            <Search aria-hidden="true" class="size-4" />
          </template>
        </Input>
        <Checkbox v-model:checked="mine">{{ $t('reviews.mine') }}</Checkbox>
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
        :scroll="{ x: 800 }"
        row-key="id"
        size="middle"
      >
        <template #emptyText>
          <Empty :description="$t('reviews.empty')" />
        </template>
        <Table.Column key="batch" :title="$t('catalog.batchCode')">
          <template #default="{ record }">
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
        </Table.Column>
        <Table.Column key="staff" :title="$t('reviews.submittedBy')">
          <template #default="{ record }">{{ record.submitted_name }}</template>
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
            <BatchReviewStatusTag :review="record" publication />
          </template>
        </Table.Column>
        <Table.Column key="actions" :title="$t('reviews.actions')">
          <template #default="{ record }">
            <RouterLink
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
      @updated="templates.reload"
    />
    <ModelQrReviewDialog
      v-if="selectedModelQrReview"
      :review-id="selectedModelQrReview.id"
      @close="selectedModelQrReview = undefined"
      @updated="qrReviews.reload"
    />
  </StaffPage>
</template>

<style scoped>
.review-status-tabs :deep(.ant-tabs-nav) {
  padding-inline: 1rem;
}
</style>
