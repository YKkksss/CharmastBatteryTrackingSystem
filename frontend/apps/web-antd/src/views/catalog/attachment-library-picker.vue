<script lang="ts" setup>
import { ArrowLeft, Check, History, RotateCw, Search } from '@vben/icons';

import type { TableColumnsType, TableProps } from 'ant-design-vue';

import type { AuthorizedFileVersion, LibraryFile } from '#/api/core/files';

import { computed, ref, shallowRef } from 'vue';

import {
  Alert,
  Button,
  Input,
  Pagination,
  Select,
  Table,
} from 'ant-design-vue';

import { fileContentUrl, libraryApi } from '#/api/core/files';
import { $t } from '#/locales';
import FileModelSelect from '#/views/files/file-model-select.vue';

import { useCatalogLoad, useTableSearch } from './catalog-state';

interface Selection {
  file: LibraryFile;
  version: AuthorizedFileVersion;
}

const props = defineProps<{
  brandId: string;
  disabled: boolean;
  multiple?: boolean;
}>();
const emit = defineEmits<{
  select: [file: LibraryFile, version: AuthorizedFileVersion];
  selectMany: [selection: Selection[]];
}>();
const page = ref(1);
const versionPage = ref(1);
const query = ref('');
const search = ref('');
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(apply);
const category = ref<string>();
const format = ref<string>();
const models = ref<string[]>([]);
const selected = shallowRef<Selection[]>([]);
const file = shallowRef<LibraryFile>();
const categories = useCatalogLoad(
  computed(() => props.brandId),
  (_brand, signal) => libraryApi.categories(signal),
);
const options = computed(() =>
  (categories.data.value?.items ?? []).map((item) => ({
    label: item.display_name,
    value: item.id,
  })),
);
const formats = ['pdf', 'jpeg', 'png', 'webp', 'gif'].map((value) => ({
  label: value.toUpperCase(),
  value,
}));
const library = useCatalogLoad(
  computed(() =>
    file.value
      ? undefined
      : {
          category_id: category.value,
          format: format.value,
          page: page.value,
          page_size: 10,
          model_id: models.value[0],
          q: search.value,
          use_brand_id: props.brandId,
        },
  ),
  libraryApi.list,
);
const versions = useCatalogLoad(
  computed(() =>
    file.value
      ? {
          fileId: file.value.id,
          brandId: props.brandId,
          page: versionPage.value,
        }
      : undefined,
  ),
  (target, signal) =>
    libraryApi.versions(
      target.fileId,
      {
        page: target.page,
        use_brand_id: target.brandId,
      },
      signal,
    ),
);
const rowSelection = computed<TableProps['rowSelection']>(() => {
  if (!props.multiple) return undefined;
  const current = file.value;
  const rows = current
    ? (versions.data.value?.items ?? []).map((version) => ({ file: current, version }))
    : (library.data.value?.items ?? []).map(latest);
  const visible = new Set(rows.map(({ version }) => version.id));
  return {
    columnWidth: 46,
    selectedRowKeys: selected.value.map(({ version }) => version.id).filter((id) => visible.has(id)),
    getCheckboxProps: () => ({ disabled: props.disabled }),
    onChange(keys) {
      if (props.disabled) return;
      const checked = new Set(keys);
      const next = new Map(selected.value.map((item) => [item.version.id, item]));
      for (const item of rows) {
        const id = item.version.id;
        if (checked.has(id)) next.set(id, item);
        else next.delete(id);
      }
      selected.value = [...next.values()];
    },
  };
});
const fileColumns = computed<TableColumnsType<LibraryFile>>(() => [
  { title: $t('files.name'), key: 'name' },
  { title: $t('files.brand'), dataIndex: 'owner_brand_name', width: 120 },
  { title: $t('files.category'), dataIndex: 'category_name', width: 150 },
  { title: $t('files.version'), key: 'version', width: 108 },
  { title: $t('files.actions'), key: 'actions', width: props.multiple ? 185 : 240 },
]);
const versionColumns = computed<TableColumnsType<AuthorizedFileVersion>>(() => [
  { title: $t('files.version'), key: 'version', width: 140 },
  { title: $t('attachments.originalName'), dataIndex: 'original_filename' },
  { title: $t('files.actions'), key: 'actions', width: 170 },
]);

function apply() {
  page.value = 1;
  search.value = query.value.trim();
}

function showVersions(record: LibraryFile) {
  scheduleSearch.cancel();
  versionPage.value = 1;
  file.value = record;
}

function paginate(current: number) {
  if (query.value.trim() === search.value) page.value = current;
  else applySearch();
}

function latest(file: LibraryFile): Selection {
  return { file, version: { ...file.current_version, grant_id: file.grant_id } };
}

function versionKey(record: LibraryFile) {
  return record.current_version.id;
}

function selectLatest(record: LibraryFile) {
  emit('select', record, latest(record).version);
}

function acceptAll() {
  if (!selected.value.length || props.disabled) return;
  emit('selectMany', [...selected.value]);
}
</script>

<template>
  <div class="attachment-picker grid min-w-0 grid-cols-1 gap-4">
    <div class="picker-toolbar">
      <div v-if="file" class="flex min-w-0 flex-wrap items-center gap-3">
        <Button @click="file = undefined">
          <template #icon><ArrowLeft aria-hidden="true" class="size-4" /></template>
          {{ $t('attachments.backToLibrary') }}
        </Button>
        <strong class="break-all">{{ file.display_name }}</strong>
      </div>
      <form v-else class="picker-filters" @submit.prevent="applySearch">
        <Input
          v-model:value="query"
          :aria-label="$t('files.search')"
          :placeholder="$t('files.search')"
          :maxlength="120"
          allow-clear
          @update:value="() => scheduleSearch()"
        />
        <Select
          v-model:value="category"
          :aria-label="$t('files.category')"
          :placeholder="$t('files.category')"
          :options="options"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="applySearch"
        />
        <FileModelSelect v-model="models" @update:model-value="applySearch" />
        <Select
          v-model:value="format"
          :aria-label="$t('files.format')"
          :placeholder="$t('files.format')"
          :options="formats"
          allow-clear
          @change="applySearch"
        />
        <Button html-type="submit">
          <template #icon><Search aria-hidden="true" class="size-4" /></template>
          {{ $t('files.apply') }}
        </Button>
      </form>
      <Button
        v-if="multiple"
        type="primary"
        class="justify-self-end"
        :disabled="disabled || !selected.length"
        @click="acceptAll"
      >
        <template #icon><Check aria-hidden="true" class="size-4" /></template>
        {{ $t('files.applySelection', { count: selected.length }) }}
      </Button>
    </div>
    <template v-if="file">
      <Alert
        v-if="versions.error.value"
        :message="versions.error.value"
        show-icon
        type="error"
      >
        <template #action
          ><Button size="small" @click="versions.reload"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          ></template
        >
      </Alert>
      <Table
        :columns="versionColumns"
        :row-selection="rowSelection"
        :scroll="{ x: 560 }"
        :data-source="versions.data.value?.items ?? []"
        :loading="versions.loading.value"
        :pagination="false"
        :locale="{ emptyText: $t('attachments.noEligibleFiles') }"
        row-key="id"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'version'">{{
            record.version_label || 'V' + record.version_no
          }}</template>
          <div
            v-else-if="column.key === 'actions'"
            class="flex flex-wrap items-center justify-center gap-3"
          >
            <a
              :href="fileContentUrl(file.id, record.id)"
              target="_blank"
              rel="noopener noreferrer"
              class="text-primary hover:underline"
              >{{ $t('files.preview') }}</a
            >
            <Button
              v-if="!multiple"
              size="small"
              :disabled="disabled"
              @click="emit('select', file, record as AuthorizedFileVersion)"
              ><template #icon
                ><Check aria-hidden="true" class="size-4" /></template
              >{{
                $t('attachments.selectFile')
              }}</Button
            >
          </div>
        </template>
      </Table>
      <Pagination
        v-if="(versions.data.value?.total ?? 0) > 10"
        v-model:current="versionPage"
        :page-size="10"
        :show-size-changer="false"
        :total="versions.data.value?.total ?? 0"
        size="small"
      />
    </template>
    <template v-else>
      <Alert
        v-if="library.error.value || categories.error.value"
        :message="library.error.value || categories.error.value"
        show-icon
        type="error"
      >
        <template #action>
          <Button size="small" @click="(library.reload(), categories.reload())"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          >
        </template>
      </Alert>
      <Table
        :columns="fileColumns"
        :row-selection="rowSelection"
        :data-source="library.data.value?.items ?? []"
        :loading="library.loading.value"
        :pagination="false"
        :locale="{ emptyText: $t('attachments.noEligibleFiles') }"
        :scroll="{ x: 840 }"
        :row-key="versionKey"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <div v-if="column.key === 'name'" class="break-all">
            <p class="font-medium">{{ record.display_name }}</p>
            <p class="text-xs text-muted-foreground">
              {{ record.current_version.original_filename }}
            </p>
          </div>
          <template v-else-if="column.key === 'version'">{{
            record.current_version.version_label ||
            'V' + record.current_version.version_no
          }}</template>
          <div
            v-else-if="column.key === 'actions'"
            class="flex flex-wrap items-center justify-center gap-3"
          >
            <a
              :href="fileContentUrl(record.id, record.current_version.id)"
              target="_blank"
              rel="noopener noreferrer"
              class="text-primary hover:underline"
              >{{ $t('files.preview') }}</a
            >
            <Button
              size="small"
              type="link"
              @click="showVersions(record as LibraryFile)"
              ><template #icon
                ><History aria-hidden="true" class="size-4" /></template
              >{{ $t('attachments.versions') }}</Button
            >
            <Button
              v-if="!multiple"
              size="small"
              :disabled="disabled"
              @click="selectLatest(record as LibraryFile)"
              ><template #icon
                ><Check aria-hidden="true" class="size-4" /></template
              >{{
                $t('attachments.selectFile')
              }}</Button
            >
          </div>
        </template>
      </Table>
      <Pagination
        v-if="(library.data.value?.total ?? 0) > 10"
        :current="page"
        :page-size="10"
        :show-size-changer="false"
        :total="library.data.value?.total ?? 0"
        size="small"
        @change="paginate"
      />
    </template>
  </div>
</template>

<style scoped>
.attachment-picker {
  container-type: inline-size;
}
.picker-toolbar,
.picker-filters {
  display: grid;
  gap: 12px;
  align-items: center;
}
.picker-toolbar {
  grid-template-columns: minmax(0, 1fr) auto;
  padding-block: 8px 4px;
}
.picker-filters {
  grid-template-columns: 1.5fr 1fr 1fr 0.7fr auto;
}
.picker-filters > * {
  min-width: 0;
}
@container (max-width: 940px) {
  .picker-toolbar {
    grid-template-columns: minmax(0, 1fr);
  }
}
@container (max-width: 760px) {
  .picker-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .picker-filters > :first-child {
    grid-column: 1 / -1;
  }
}
</style>
