<script lang="ts" setup>
import { Download, Eraser, Eye, RotateCw, Search, Upload } from '@vben/icons';

import type { TableColumnsType } from 'ant-design-vue';

import type { LibraryFile } from '#/api/core/files';

import { computed, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  Alert,
  Button,
  Empty,
  Input,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { getBrandOptionsApi } from '#/api/core/brands';
import { fileContentUrl, libraryApi } from '#/api/core/files';
import StaffPage from '#/components/staff-page.vue';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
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
import UploadDialog from './upload-dialog.vue';

const route = useRoute();
const router = useRouter();
const { allows } = useStaffPermissions();
const canUpload = computed(() => allows('file.upload'));
const showUpload = ref(false);
const page = computed(() => pageIn(route.query.page));
const pageSize = computed(() => pageSizeIn(route.query.page_size));
const filters = computed(() => ({
  brand: paramText(route.query.owner_brand_id) || undefined,
  category: paramText(route.query.category_id) || undefined,
  format: paramText(route.query.format) || undefined,
  q: paramText(route.query.q),
}));
const form = reactive({ ...filters.value });
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  if (route.name === 'FileLibrary') apply();
});
watch(filters, (value) => Object.assign(form, value));
const response = useCatalogLoad(
  computed(() => ({
    category_id: filters.value.category,
    format: filters.value.format,
    owner_brand_id: filters.value.brand,
    page: page.value,
    page_size: pageSize.value,
    q: filters.value.q,
  })),
  libraryApi.list,
);
const { data, error, loading, reload } = response;
const brands = useCatalogLoad(
  computed(() => true),
  async (_enabled, signal) => {
    const options = [];
    for (let index = 1; ; index += 1) {
      const result = await getBrandOptionsApi(index, signal);
      options.push(...result.items);
      if (!result.items.length || options.length >= result.total)
        return options;
    }
  },
);
const categories = useCatalogLoad(
  computed(() => true),
  (_enabled, signal) => libraryApi.categories(signal),
);
const allowedBrands = computed(() =>
  (brands.data.value ?? [])
    .filter((item) => item.status === 'active')
    .map((item) => ({ label: item.internal_name, value: item.id })),
);
const allBrands = computed(() =>
  (brands.data.value ?? []).map((item) => ({
    label: item.internal_name,
    value: item.id,
  })),
);
const categoryOptions = computed(() =>
  (categories.data.value?.items ?? []).map((item) => ({
    label: item.display_name,
    value: item.id,
  })),
);
const filterError = computed(
  () => brands.error.value || categories.error.value,
);
const formats = ['pdf', 'jpeg', 'png', 'webp', 'gif'].map((value) => ({
  label: value.toUpperCase(),
  value,
}));
const { rowSelection } = usePageRowSelection(() => data.value?.items);
const columns = computed<TableColumnsType<LibraryFile>>(() => [
  { title: $t('files.name'), key: 'name', width: 252 },
  { title: $t('files.category'), dataIndex: 'category_name', width: 156 },
  { title: $t('files.brand'), dataIndex: 'owner_brand_name', width: 130 },
  { title: $t('files.version'), key: 'version', width: 98 },
  { title: $t('files.size'), key: 'size', width: 105 },
  { title: $t('files.uploader'), key: 'uploader', width: 145 },
  { title: $t('files.when'), key: 'time', width: 160 },
  { title: $t('files.actions'), key: 'actions', width: 150, fixed: 'right' },
]);

function apply(values = form, current = 1, size = pageSize.value) {
  scheduleSearch.cancel();
  void router.replace({
    name: 'FileLibrary',
    query: queryValues({
      owner_brand_id: values.brand,
      category_id: values.category,
      format: values.format,
      q: values.q.trim(),
      page: current,
      page_size: size,
    }),
  });
}

function paginate(current: number, size: number) {
  if (form.q.trim() === filters.value.q) apply(filters.value, current, size);
  else apply(form, 1, size);
}

function clear() {
  Object.assign(form, {
    brand: undefined,
    category: undefined,
    format: undefined,
    q: '',
  });
  apply();
}
function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MiB`;
}
function refreshOptions() {
  if (brands.error.value) brands.reload();
  if (categories.error.value) categories.reload();
}
</script>

<template>
  <StaffPage>
    <header class="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-[26px] font-semibold leading-tight">
          {{ $t('files.title') }}
        </h1>
        <p class="mt-2 text-sm text-muted-foreground">
          {{ $t('files.subtitle') }}
        </p>
      </div>
      <Button
        v-if="canUpload"
        type="primary"
        :disabled="!allowedBrands.length || !categoryOptions.length"
        @click="showUpload = true"
        ><template #icon><Upload aria-hidden="true" class="size-4" /></template>
        {{ $t('files.upload') }}
      </Button>
    </header>
    <Alert
      v-if="filterError"
      class="mb-3"
      :message="filterError"
      show-icon
      type="warning"
    >
      <template #action>
        <Button size="small" @click="refreshOptions"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Alert v-if="error" class="mb-3" :message="error" show-icon type="error">
      <template #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <div class="overflow-hidden rounded-lg border border-border bg-card">
      <form
        class="flex flex-wrap items-center gap-2 p-3"
        @submit.prevent="applySearch"
      >
        <Input
          v-model:value="form.q"
          :aria-label="$t('files.search')"
          :placeholder="$t('files.search')"
          :maxlength="120"
          class="!w-64"
          allow-clear
          @press-enter.prevent="applySearch"
          @update:value="() => scheduleSearch()"
        />
        <Select
          v-model:value="form.brand"
          :aria-label="$t('files.brand')"
          :placeholder="$t('files.brand')"
          :options="allBrands"
          class="w-40"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="applySearch"
        />
        <Select
          v-model:value="form.category"
          :aria-label="$t('files.category')"
          :placeholder="$t('files.category')"
          :options="categoryOptions"
          class="w-44"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="applySearch"
        />
        <Select
          v-model:value="form.format"
          :aria-label="$t('files.format')"
          :placeholder="$t('files.format')"
          :options="formats"
          class="w-24"
          allow-clear
          @change="applySearch"
        />
        <Button html-type="submit"
          ><template #icon
            ><Search aria-hidden="true" class="size-4" /></template
          >{{ $t('files.apply') }}</Button
        >
        <Button type="text" @click="clear"
          ><template #icon
            ><Eraser aria-hidden="true" class="size-4" /></template
          >{{ $t('files.reset') }}</Button
        >
      </form>
      <Skeleton v-if="loading && !data" active class="p-4" />
      <Table
        v-else-if="data"
        :columns="columns"
        :row-selection="rowSelection"
        :data-source="data.items"
        :pagination="false"
        :loading="{ spinning: loading, delay: 200 }"
        :scroll="{ x: 1150 }"
        row-key="id"
      >
        <template #emptyText>
          <Empty
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
            :description="$t('files.empty')"
          />
        </template>
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'name'">
            <div class="break-all font-medium">{{ record.display_name }}</div>
            <div class="break-all text-xs text-muted-foreground">
              {{ record.current_version.original_filename }}
            </div>
          </template>
          <template v-else-if="column.key === 'version'">
            <Tag>{{
              record.current_version.version_label ||
              'V' + record.current_version.version_no
            }}</Tag>
          </template>
          <template v-else-if="column.key === 'size'">{{
            formatSize(record.current_version.byte_size)
          }}</template>
          <template v-else-if="column.key === 'uploader'">{{
            record.current_version.uploaded_by_name
          }}</template>
          <template v-else-if="column.key === 'time'">{{
            displayTime(record.current_version.uploaded_at)
          }}</template>
          <div
            v-else-if="column.key === 'actions'"
            class="flex justify-center gap-3"
          >
            <a
              class="inline-flex items-center gap-1.5 text-primary hover:underline"
              :href="fileContentUrl(record.id, record.current_version.id)"
              target="_blank"
              rel="noopener noreferrer"
              ><Eye aria-hidden="true" class="size-4" />{{
                $t('files.preview')
              }}</a
            >
            <a
              class="inline-flex items-center gap-1.5 text-primary hover:underline"
              :href="fileContentUrl(record.id, record.current_version.id, true)"
              ><Download aria-hidden="true" class="size-4" />{{
                $t('files.download')
              }}</a
            >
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
    </div>
    <UploadDialog
      v-if="canUpload"
      v-model:open="showUpload"
      :brands="allowedBrands"
      :categories="categories.data.value?.items ?? []"
      :initial-brand="filters.brand"
      @saved="reload"
    />
  </StaffPage>
</template>
