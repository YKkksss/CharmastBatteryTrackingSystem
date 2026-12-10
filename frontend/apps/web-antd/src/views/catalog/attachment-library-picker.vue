<script lang="ts" setup>
import { ArrowLeft, Check, History, RotateCw, Search } from '@vben/icons';

import type { TableColumnsType } from 'ant-design-vue';

import type { AuthorizedFileVersion, LibraryFile } from '#/api/core/files';

import { computed, ref, shallowRef } from 'vue';

import {
  Alert,
  Button,
  Form,
  Input,
  Pagination,
  Select,
  Table,
} from 'ant-design-vue';

import { fileContentUrl, libraryApi } from '#/api/core/files';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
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
const selected = ref<Selection[]>([]);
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
const { rowSelection: fileSelection } = usePageRowSelection(
  () => library.data.value?.items,
);
const { rowSelection: versionSelection } = usePageRowSelection(
  () => versions.data.value?.items,
);
const fileColumns = computed<TableColumnsType<LibraryFile>>(() => [
  { title: $t('files.name'), key: 'name' },
  { title: $t('files.brand'), dataIndex: 'owner_brand_name', width: 120 },
  { title: $t('files.category'), dataIndex: 'category_name', width: 150 },
  { title: $t('files.version'), key: 'version', width: 108 },
  { title: $t('files.actions'), key: 'actions', width: 240 },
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

function toggle(file: LibraryFile, version: AuthorizedFileVersion) {
  if (!props.multiple) {
    emit('select', file, version);
    return;
  }
  if (selected.value.some((item) => item.version.id === version.id)) {
    selected.value = selected.value.filter(
      (item) => item.version.id !== version.id,
    );
  } else {
    selected.value.push({ file, version });
  }
}

function selectLatest(record: LibraryFile) {
  toggle(record, {
    ...record.current_version,
    grant_id: record.grant_id,
  });
}

function selectVersion(version: AuthorizedFileVersion) {
  if (file.value) toggle(file.value, version);
}

function acceptAll() {
  if (!selected.value.length || props.disabled) return;
  emit('selectMany', [...selected.value]);
  selected.value = [];
}
</script>

<template>
  <div class="grid gap-4">
    <div v-if="multiple" class="flex justify-end">
      <Button
        type="primary"
        :disabled="disabled || !selected.length"
        @click="acceptAll"
      >
        {{ $t('files.applySelection', { count: selected.length }) }}
      </Button>
    </div>
    <template v-if="file">
      <div class="flex flex-wrap items-center gap-3">
        <Button size="small" @click="file = undefined"
          ><template #icon
            ><ArrowLeft aria-hidden="true" class="size-4" /></template
          >{{ $t('attachments.backToLibrary') }}</Button
        >
        <strong class="break-all">{{ file.display_name }}</strong>
      </div>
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
        :row-selection="versionSelection"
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
              size="small"
              :disabled="disabled"
              :type="
                selected.some((item) => item.version.id === record.id)
                  ? 'primary'
                  : 'default'
              "
              @click="selectVersion(record as AuthorizedFileVersion)"
              ><template #icon
                ><Check aria-hidden="true" class="size-4" /></template
              >{{
                $t(multiple ? 'files.multiSelect' : 'attachments.selectFile')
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
      <Form layout="inline" class="gap-y-2" @finish="applySearch">
        <Input
          v-model:value="query"
          :aria-label="$t('files.search')"
          :placeholder="$t('files.search')"
          :maxlength="120"
          class="!w-56"
          allow-clear
          @press-enter.prevent="applySearch"
          @update:value="() => scheduleSearch()"
        />
        <Select
          v-model:value="category"
          :aria-label="$t('files.category')"
          :placeholder="$t('files.category')"
          :options="options"
          class="w-44"
          allow-clear
          show-search
          option-filter-prop="label"
          @change="applySearch"
        />
        <FileModelSelect
          v-model="models"
          :brand="brandId"
          class="w-40"
          @update:model-value="applySearch"
        />
        <Select
          v-model:value="format"
          :aria-label="$t('files.format')"
          :placeholder="$t('files.format')"
          :options="formats"
          class="w-28"
          allow-clear
          @change="applySearch"
        />
        <Button html-type="submit"
          ><template #icon
            ><Search aria-hidden="true" class="size-4" /></template
          >{{ $t('files.apply') }}</Button
        >
      </Form>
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
        :row-selection="fileSelection"
        :data-source="library.data.value?.items ?? []"
        :loading="library.loading.value"
        :pagination="false"
        :locale="{ emptyText: $t('attachments.noEligibleFiles') }"
        :scroll="{ x: 710 }"
        row-key="id"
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
              size="small"
              :disabled="disabled"
              :type="
                selected.some(
                  (item) => item.version.id === record.current_version.id,
                )
                  ? 'primary'
                  : 'default'
              "
              @click="selectLatest(record as LibraryFile)"
              ><template #icon
                ><Check aria-hidden="true" class="size-4" /></template
              >{{
                $t(multiple ? 'files.multiSelect' : 'attachments.selectFile')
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
