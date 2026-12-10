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
  Modal,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { getBrandOptionsApi } from '#/api/core/brands';
import { fileContentUrl, fileThumbnailUrl, libraryApi } from '#/api/core/files';
import { getApiMessage } from '#/api/request';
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
import FileCategoriesDialog from './file-categories-dialog.vue';
import FileModelSelect from './file-model-select.vue';

const route = useRoute();
const router = useRouter();
const { administrator, allows } = useStaffPermissions();
const canUpload = computed(() => allows('file.upload'));
const inTrash = computed(() => route.name === 'FileLibraryTrash');
const section = computed(() =>
  inTrash.value ? 'FileLibraryTrash' : 'FileLibrary',
);
const showUpload = ref(false);
const showCategories = ref(false);
const showQuota = ref(false);
const quota = useCatalogLoad(
  computed(() => showQuota.value || undefined),
  (_visible, signal) => libraryApi.quota(signal),
);
const actionError = ref('');
const page = computed(() => pageIn(route.query.page));
const pageSize = computed(() => pageSizeIn(route.query.page_size));
const filters = computed(() => ({
  brand: paramText(route.query.owner_brand_id) || undefined,
  applicableBrand: paramText(route.query.use_brand_id) || undefined,
  category: paramText(route.query.category_id) || undefined,
  format: paramText(route.query.format) || undefined,
  model: paramText(route.query.model_id) || undefined,
  q: paramText(route.query.q),
}));
const form = reactive({ ...filters.value });
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  if (route.name === section.value) apply();
});
watch(filters, (value) => Object.assign(form, value));
const response = useCatalogLoad(
  computed(() =>
    !inTrash.value || administrator.value
      ? {
          category_id: filters.value.category,
          format: filters.value.format,
          owner_brand_id: filters.value.brand,
          use_brand_id: filters.value.applicableBrand,
          model_id: filters.value.model,
          page: page.value,
          page_size: pageSize.value,
          q: filters.value.q,
          trashed: inTrash.value || undefined,
        }
      : undefined,
  ),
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
  { title: $t('files.models'), key: 'models', width: 140 },
  { title: $t('files.version'), key: 'version', width: 98 },
  { title: $t('files.size'), key: 'size', width: 105 },
  { title: $t('files.uploader'), key: 'uploader', width: 145 },
  {
    title: $t(inTrash.value ? 'files.retainedUntil' : 'files.when'),
    key: 'time',
    width: 160,
  },
  { title: $t('files.actions'), key: 'actions', width: 240, fixed: 'right' },
]);

function apply(values = form, current = 1, size = pageSize.value) {
  scheduleSearch.cancel();
  void router.replace({
    name: section.value,
    query: queryValues({
      owner_brand_id: values.brand,
      use_brand_id: values.applicableBrand,
      category_id: values.category,
      format: values.format,
      model_id: values.model,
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
    applicableBrand: undefined,
    category: undefined,
    format: undefined,
    model: undefined,
    q: '',
  });
  apply();
}
function selectModel(values: string[]) {
  form.model = values[0];
  applySearch();
}

function brandChanged() {
  form.model = undefined;
  applySearch();
}

function openFile(file: LibraryFile) {
  void router.push({
    name: 'FileLibraryDetail',
    params: { fileId: file.id },
    query: { ...route.query, trash: inTrash.value ? '1' : undefined },
  });
}

function confirmTrashAction(file: LibraryFile, action: 'purge' | 'restore') {
  Modal.confirm({
    title: $t(`files.${action}Confirm`),
    content: file.display_name,
    okText: $t(`files.${action}Action`),
    cancelText: $t('files.cancel'),
    okType: action === 'purge' ? 'danger' : 'primary',
    onOk: async () => {
      actionError.value = '';
      try {
        await libraryApi[action](file.id, file.version);
        if (page.value > 1 && data.value?.items.length === 1)
          apply(filters.value, page.value - 1);
        else reload();
      } catch (reason) {
        actionError.value = getApiMessage(reason, $t('files.uploadFailed'));
      }
    },
  });
}
function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KiB`;
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GiB`;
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
          {{ $t(inTrash ? 'files.trash' : 'files.title') }}
        </h1>
        <p class="mt-2 text-sm text-muted-foreground">
          {{ $t(inTrash ? 'files.trashSubtitle' : 'files.subtitle') }}
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <Button v-if="inTrash" @click="router.push({ name: 'FileLibrary' })">{{
          $t('files.back')
        }}</Button>
        <template v-else>
          <Button @click="showQuota = true">{{ $t('files.quota') }}</Button>
          <Button
            v-if="administrator"
            @click="router.push({ name: 'FileLibraryTrash' })"
            >{{ $t('files.trash') }}</Button
          >
          <Button v-if="administrator" @click="showCategories = true">{{
            $t('files.manageCategories')
          }}</Button>
          <Button
            v-if="canUpload"
            type="primary"
            :disabled="!allowedBrands.length || !categoryOptions.length"
            @click="showUpload = true"
            ><template #icon
              ><Upload aria-hidden="true" class="size-4"
            /></template>
            {{ $t('files.upload') }}
          </Button>
        </template>
      </div>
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
    <Alert
      v-if="error || actionError"
      class="mb-3"
      :message="error || actionError"
      show-icon
      type="error"
    >
      <template #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Alert
      v-if="inTrash && !administrator"
      :message="$t('files.trashPermission')"
      show-icon
      type="warning"
    />
    <div v-else class="overflow-hidden rounded-lg border border-border bg-card">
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
          @change="brandChanged"
        />
        <Select
          v-if="!inTrash"
          v-model:value="form.applicableBrand"
          :aria-label="$t('files.applicableBrand')"
          :placeholder="$t('files.applicableBrand')"
          :options="allBrands"
          class="w-40"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="brandChanged"
        />
        <FileModelSelect
          :model-value="form.model ? [form.model] : []"
          :brand="form.applicableBrand || form.brand"
          class="w-44"
          @update:model-value="selectModel"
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
        :scroll="{ x: 1350 }"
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
            <div class="flex items-center gap-3">
              <img
                v-if="
                  !inTrash &&
                  record.current_version.media_type.startsWith('image/')
                "
                :src="fileThumbnailUrl(record.id, record.current_version.id)"
                :alt="record.display_name"
                loading="lazy"
                class="size-9 shrink-0 rounded border border-border object-contain"
              />
              <div class="min-w-0">
                <button
                  type="button"
                  class="break-all text-left font-medium text-primary hover:underline"
                  @click="openFile(record as LibraryFile)"
                >
                  {{ record.display_name }}
                </button>
                <p class="break-all text-xs text-muted-foreground">
                  {{ record.current_version.original_filename }}
                </p>
              </div>
            </div>
          </template>
          <div v-else-if="column.key === 'models'" class="flex flex-wrap gap-1">
            <Tag v-for="item in record.models ?? []" :key="item.id">{{
              item.brand_model
            }}</Tag>
            <span v-if="!record.models?.length" class="text-muted-foreground"
              >—</span
            >
          </div>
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
            displayTime(
              (inTrash
                ? record.purge_after
                : record.current_version.uploaded_at) || '',
            )
          }}</template>
          <div
            v-else-if="column.key === 'actions'"
            class="flex justify-center gap-3"
          >
            <template v-if="!inTrash">
              <a
                class="inline-flex items-center gap-1.5 text-primary hover:underline"
                :href="fileContentUrl(record.id, record.current_version.id)"
                target="_blank"
                rel="noopener noreferrer"
                ><Eye aria-hidden="true" class="size-4" />{{
                  $t('files.preview')
                }}</a
              >
              <Button
                type="link"
                size="small"
                @click="openFile(record as LibraryFile)"
                >{{ $t('files.details') }}</Button
              >
            </template>
            <template v-else>
              <Button
                type="link"
                size="small"
                @click="openFile(record as LibraryFile)"
                >{{ $t('files.references') }}</Button
              >
              <Button
                type="link"
                size="small"
                @click="confirmTrashAction(record as LibraryFile, 'restore')"
                >{{ $t('files.restoreAction') }}</Button
              >
              <Button
                type="link"
                size="small"
                danger
                :disabled="
                  !record.purge_after ||
                  +new Date(record.purge_after) > Date.now()
                "
                @click="confirmTrashAction(record as LibraryFile, 'purge')"
                >{{ $t('files.purgeAction') }}</Button
              >
            </template>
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
      v-if="canUpload && !inTrash"
      v-model:open="showUpload"
      :brands="allowedBrands"
      :categories="categories.data.value?.items ?? []"
      :initial-brand="filters.brand"
      @saved="reload"
    />
    <FileCategoriesDialog
      v-if="administrator && !inTrash"
      v-model:open="showCategories"
      @changed="
        categories.reload();
        reload();
      "
    />
    <Modal
      v-model:open="showQuota"
      :title="$t('files.quota')"
      :footer="null"
      centered
    >
      <Skeleton v-if="quota.loading.value" active />
      <Alert
        v-else-if="quota.error.value"
        :message="quota.error.value"
        type="error"
        show-icon
      />
      <dl v-else-if="quota.data.value" class="grid grid-cols-2 gap-2">
        <dt>{{ $t('files.quotaUsed') }}</dt>
        <dd>{{ formatSize(quota.data.value.used_bytes) }}</dd>
        <dt>{{ $t('files.quotaReserved') }}</dt>
        <dd>{{ formatSize(quota.data.value.reserved_bytes) }}</dd>
        <dt>{{ $t('files.quotaTotal') }}</dt>
        <dd>{{ formatSize(quota.data.value.capacity_bytes) }}</dd>
        <dt>{{ $t('files.quotaFile') }}</dt>
        <dd>{{ formatSize(quota.data.value.max_file_bytes) }}</dd>
        <dt>{{ $t('files.quotaBatch') }}</dt>
        <dd>{{ formatSize(quota.data.value.max_batch_bytes) }}</dd>
      </dl>
    </Modal>
  </StaffPage>
</template>
