<script lang="ts" setup>
import {
  ArrowLeft,
  Inbox,
  LayoutGrid,
  Trash2,
  Undo2,
  Info,
  Download,
  Eraser,
  Eye,
  RotateCw,
  Search,
  Upload,
} from '@vben/icons';

import type { TableColumnsType } from 'ant-design-vue';

import type { LibraryFile } from '#/api/core/files';

import { useMediaQuery } from '@vueuse/core';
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
import FileBadge from './file-badge.vue';
import { canPurge, formatSize } from './file-display';
import {
  activeFileCategories,
  fileContentUrl,
  fileThumbnailUrl,
  libraryApi,
} from '#/api/core/files';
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
import FileCategoriesDrawer from './file-categories-drawer.vue';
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
const categoryDrawer = ref<InstanceType<typeof FileCategoriesDrawer>>();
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
const filtered = computed(() => Object.values(filters.value).some(Boolean));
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
  (_enabled, signal) => activeFileCategories(signal),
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
const categoryOptions = computed(() => categories.data.value ?? []);
const filterError = computed(
  () => brands.error.value || categories.error.value,
);
const formats = ['pdf', 'jpeg', 'png', 'webp', 'gif'].map((value) => ({
  label: value.toUpperCase(),
  value,
}));
const { rowSelection } = usePageRowSelection(() => data.value?.items);
const compact = useMediaQuery('(max-width: 1199px)');
const stacked = computed(() => compact.value && inTrash.value);
const columns = computed<TableColumnsType<LibraryFile>>(() =>
  inTrash.value
    ? [
        { title: $t('files.name'), key: 'name' },
        { title: $t('files.category'), key: 'classification', width: 175 },
        { title: $t('files.trashedAt'), key: 'trashed', width: 175 },
        { title: $t('files.retainedUntil'), key: 'time', width: 170 },
        { title: $t('files.actions'), key: 'actions', width: 260 },
      ]
    : [
        { title: $t('files.name'), key: 'name', width: 252 },
        { title: $t('files.category'), dataIndex: 'category_name', width: 156 },
        { title: $t('files.brand'), dataIndex: 'owner_brand_name', width: 130 },
        { title: $t('files.models'), key: 'models', width: 140 },
        { title: $t('files.version'), key: 'version', width: 98 },
        { title: $t('files.size'), key: 'size', width: 105 },
        { title: $t('files.uploader'), key: 'uploader', width: 145 },
        {
          title: $t('files.when'),
          key: 'time',
          width: 160,
        },
        {
          title: $t('files.actions'),
          key: 'actions',
          width: 240,
          fixed: compact.value ? undefined : 'right',
        },
      ],
);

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

function openFile(file: LibraryFile, references = false) {
  void router.push({
    name: 'FileLibraryDetail',
    params: { fileId: file.id },
    query: {
      ...route.query,
      tab: references ? 'references' : undefined,
      trash: inTrash.value ? '1' : undefined,
    },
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
function refreshOptions() {
  if (brands.error.value) brands.reload();
  if (categories.error.value) categories.reload();
}
</script>

<template>
  <StaffPage>
    <header class="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1
          class="flex gap-3 items-center text-[26px] font-semibold leading-tight"
        >
          <Trash2
            v-if="inTrash"
            class="size-6 text-amber-600"
            aria-hidden="true"
          />
          <span
            v-if="inTrash && data"
            class="order-last rounded-md bg-muted px-2 py-1 text-sm text-muted-foreground"
            >{{ data.total }}</span
          >
          {{ $t(inTrash ? 'files.trash' : 'files.title') }}
        </h1>
        <p class="mt-2 text-sm text-muted-foreground">
          {{ $t(inTrash ? 'files.trashSubtitle' : 'files.subtitle') }}
        </p>
      </div>
      <div class="file-tools">
        <Button v-if="inTrash" @click="router.push({ name: 'FileLibrary' })"
          ><template #icon><ArrowLeft class="size-4" /></template
          >{{ $t('files.back') }}</Button
        >
        <template v-else>
          <Button class="toned quota" @click="showQuota = true"
            ><template #icon><Inbox class="size-4" /></template
            >{{ $t('files.quota') }}</Button
          >
          <Button
            v-if="administrator"
            class="toned recycle"
            @click="router.push({ name: 'FileLibraryTrash' })"
          >
            <template #icon><Trash2 class="size-4" /></template
            >{{ $t('files.trash') }}</Button
          >
          <Button
            v-if="administrator"
            class="toned classify"
            @click="categoryDrawer?.open()"
            ><template #icon><LayoutGrid class="size-4" /></template
            >{{ $t('files.manageCategories') }}</Button
          >
          <Button v-if="canUpload" type="primary" @click="showUpload = true"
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
      <div
        v-if="inTrash"
        class="flex items-center gap-2 border-b bg-muted/50 px-5 py-3 text-sm text-muted-foreground"
      >
        <Info class="size-4 shrink-0" />{{ $t('files.trashPolicy') }}
      </div>
      <form
        class="file-filters grid items-center gap-2 p-4"
        :class="{ 'trash-filters': inTrash }"
        @submit.prevent="applySearch"
      >
        <Input
          v-model:value="form.q"
          :aria-label="$t('files.search')"
          :placeholder="$t('files.search')"
          :maxlength="120"
          allow-clear
          @press-enter.prevent="applySearch"
          @update:value="() => scheduleSearch()"
        />
        <Select
          v-model:value="form.brand"
          :aria-label="$t('files.brand')"
          :placeholder="$t('files.brand')"
          :options="allBrands"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="applySearch"
        />
        <Select
          v-if="!inTrash"
          v-model:value="form.applicableBrand"
          :aria-label="$t('files.applicableBrand')"
          :placeholder="$t('files.applicableBrand')"
          :options="allBrands"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="applySearch"
        />
        <FileModelSelect
          :model-value="form.model ? [form.model] : []"
          @update:model-value="selectModel"
        />
        <Select
          v-model:value="form.category"
          :aria-label="$t('files.category')"
          :placeholder="$t('files.category')"
          :options="categoryOptions"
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
        :class="{ 'stacked-files': stacked }"
        :show-header="!stacked"
        :row-selection="stacked ? undefined : rowSelection"
        :data-source="data.items"
        :pagination="false"
        :loading="{ spinning: loading, delay: 200 }"
        :scroll="{ x: stacked ? '100%' : inTrash ? 1000 : 1350 }"
        row-key="id"
      >
        <template #emptyText>
          <Empty
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
            :description="
              $t(inTrash && !filtered ? 'files.trashEmpty' : 'files.empty')
            "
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
              <FileBadge v-else :type="record.current_version.media_type" />
              <div class="min-w-0 text-left">
                <button
                  type="button"
                  class="break-all text-left font-medium text-primary hover:underline"
                  @click="openFile(record as LibraryFile)"
                >
                  {{ record.display_name }}
                </button>
                <p
                  v-if="
                    record.display_name !==
                    record.current_version.original_filename
                  "
                  class="break-all text-xs text-muted-foreground"
                >
                  {{ record.current_version.original_filename }}
                </p>
                <p
                  v-if="inTrash"
                  class="mt-1 break-all text-xs text-muted-foreground"
                >
                  {{
                    record.current_version.version_label ||
                    'V' + record.current_version.version_no
                  }}
                  · {{ formatSize(record.current_version.byte_size) }}
                </p>
              </div>
            </div>
          </template>
          <div v-else-if="column.key === 'classification'" class="break-words">
            {{ record.category_name }}
            <div
              v-if="record.owner_brand_name || record.models?.length"
              class="text-xs text-muted-foreground"
            >
              {{
                [
                  record.owner_brand_name,
                  ...(record.models ?? []).map(
                    (model: { brand_model: string }) => model.brand_model,
                  ),
                ]
                  .filter(Boolean)
                  .join(' · ')
              }}
            </div>
          </div>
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
          <div v-else-if="column.key === 'trashed'">
            <span v-if="stacked" class="text-muted-foreground"
              >{{ $t('files.trashedAt') }} · </span
            >{{ displayTime(record.trashed_at) }}
            <div class="text-xs text-muted-foreground break-all">
              {{ $t('files.uploader') }} ·
              {{ record.current_version.uploaded_by_name }}
            </div>
          </div>
          <div
            v-else-if="column.key === 'time' && inTrash"
            :class="
              stacked
                ? 'flex flex-wrap items-center gap-2'
                : 'grid justify-items-center gap-1'
            "
          >
            <Tag
              :color="canPurge(record.purge_after) ? 'orange' : 'blue'"
              class="!m-0"
              >{{
                $t(
                  canPurge(record.purge_after)
                    ? 'files.canPurge'
                    : 'files.retaining',
                )
              }}</Tag
            >
            <span class="text-xs text-muted-foreground"
              >{{ stacked ? $t('files.retainedUntil') + ' · ' : ''
              }}{{ displayTime(record.purge_after || '') }}</span
            >
          </div>
          <template v-else-if="column.key === 'time'">{{
            displayTime(record.current_version.uploaded_at)
          }}</template>
          <div
            v-else-if="column.key === 'actions'"
            class="flex flex-wrap items-center justify-center"
            :class="inTrash ? 'gap-1' : 'gap-2'"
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
                @click="openFile(record as LibraryFile, true)"
                >{{ $t('files.references') }}</Button
              >
              <Button
                type="link"
                size="small"
                @click="confirmTrashAction(record as LibraryFile, 'restore')"
                ><template #icon><Undo2 class="size-4" /></template
                >{{ $t('files.restoreAction') }}</Button
              >
              <Button
                type="link"
                size="small"
                danger
                :disabled="!canPurge(record.purge_after)"
                @click="confirmTrashAction(record as LibraryFile, 'purge')"
                >{{ $t('files.purgeAction') }}</Button
              >
            </template>
            <a
              v-if="!inTrash"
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
      :categories="categoryOptions"
      @saved="reload"
    />
    <FileCategoriesDrawer
      v-if="administrator && !inTrash"
      ref="categoryDrawer"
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
      <dl v-else-if="quota.data.value" class="grid grid-cols-2 gap-x-4 gap-y-5 py-4">
        <dt>{{ $t('files.quotaUsed') }}</dt>
        <dd>{{ formatSize(quota.data.value.used_bytes) }}</dd>
        <dt>{{ $t('files.quotaReserved') }}</dt>
        <dd>{{ formatSize(quota.data.value.reserved_bytes) }}</dd>
        <dt>{{ $t('files.quotaTotal') }}</dt>
        <dd>{{ quota.data.value.capacity_bytes ? formatSize(quota.data.value.capacity_bytes) : $t('files.unlimited') }}</dd>
        <dt>{{ $t('files.growthAlert') }}</dt>
        <dd>100 GB</dd>
        <dt>{{ $t('files.quotaFile') }}</dt>
        <dd>{{ formatSize(quota.data.value.max_file_bytes) }}</dd>
        <dt>{{ $t('files.quotaBatch') }}</dt>
        <dd>{{ formatSize(quota.data.value.max_batch_bytes) }}</dd>
      </dl>
    </Modal>
  </StaffPage>
</template>
<style scoped src="./file-actions.css"></style>
<style scoped>
.file-filters {
  grid-template-columns:
    minmax(160px, 1.55fr) repeat(4, minmax(112px, 1fr))
    minmax(90px, 0.7fr) auto auto;
}
.trash-filters {
  grid-template-columns:
    minmax(160px, 1.55fr) repeat(3, minmax(112px, 1fr))
    minmax(90px, 0.7fr) auto auto;
}
.file-filters :deep(.ant-select) {
  min-width: 0;
}
@media (width<1320px) {
  .file-filters {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
  .trash-filters :deep(.ant-input-affix-wrapper) {
    grid-column: span 2;
  }
}
@media (width<880px) {
  .file-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .file-filters :deep(.ant-input-affix-wrapper),
  .file-filters:not(.trash-filters) :deep(.ant-select:last-of-type) {
    grid-column: 1/-1;
  }
}
</style>
