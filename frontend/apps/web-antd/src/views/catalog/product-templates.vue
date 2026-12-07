<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { BrandReference } from '#/api/core/brands';
import type { ProductTemplate } from '#/api/core/product-content';

import { computed, ref, useTemplateRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Eye, Plus, RotateCw, Search, SquarePen } from '@vben/icons';

import {
  Alert,
  Button,
  Empty,
  Form,
  FormItem,
  Input,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { contentApi } from '#/api/core/product-content';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import {
  displayTime,
  useCatalogBrand,
  useCatalogLoad,
  useTableSearch,
} from './catalog-state';
import ContentEditorDrawer from './content-editor-drawer.vue';

const editor = useTemplateRef('editor');
const { allows } = useStaffPermissions();
const workspace = useCatalogBrand('CatalogProductTemplates', {
  allowAllBrands: true,
});
const brandId = ref('');
const brandOptions = computed(() => [
  { label: $t('catalog.allBrands'), value: '' },
  ...workspace.brandOptions.value,
]);
const brandById = computed(
  () => new Map(workspace.brands.value?.map((item) => [item.id, item])),
);
const canCreate = computed(
  () =>
    allows('template.create') &&
    (brandId.value
      ? brandById.value.get(brandId.value)?.status === 'active'
      : workspace.modelCreationBrandOptions.value.some(
          (item) => !item.disabled,
        )),
);
const creationBrandId = ref<string>();
const creationBrand = computed(() =>
  brandById.value.get(creationBrandId.value ?? ''),
);
let pendingBrand: BrandReference | undefined;
const [BrandModal, brandModal] = useVbenModal({
  onClickOutside() {
    dismissBrandPicker();
  },
  onClosed() {
    const selected = pendingBrand;
    pendingBrand = undefined;
    creationBrandId.value = undefined;
    if (selected) open(selected);
  },
  onConfirm: confirmTemplateBrand,
});
const dismissBrandPicker = useDialogDismiss({
  close: () => brandModal.close(),
  isDirty: () => Boolean(creationBrandId.value),
});
const search = ref('');
const term = ref('');
const { apply: applySearch, schedule: scheduleSearch } =
  useTableSearch(searchTemplates);
const page = ref(1);
const size = ref(20);
const data = useCatalogLoad(
  computed(() =>
    workspace.brands.value
      ? ([
          brandId.value || undefined,
          term.value,
          page.value,
          size.value,
        ] as const)
      : undefined,
  ),
  ([id, q, current, limit], signal) =>
    contentApi.templates(id, q, current, limit, signal),
);

const { rowSelection } = usePageRowSelection(() => data.data.value?.items);
const columns = computed<TableColumnsType<ProductTemplate>>(() => [
  { key: 'brand', title: $t('catalog.brand'), width: 145 },
  { dataIndex: 'name', title: $t('content-editor.templateName'), width: 220 },
  { dataIndex: 'description', title: $t('content-editor.templateDescription') },
  { key: 'version', title: $t('content-editor.templateVersion'), width: 130 },
  { key: 'updated_at', title: $t('catalog.recentChange'), width: 170 },
  { key: 'actions', title: $t('catalog.operations'), width: 180 },
]);

function changeBrand(value: unknown) {
  if (typeof value !== 'string') return;
  brandId.value = value;
  applySearch();
}

function searchTemplates() {
  page.value = 1;
  term.value = search.value.trim();
}

function paginate(current: number, limit: number) {
  size.value = limit;
  if (search.value.trim() !== term.value) applySearch();
  else page.value = current;
}

async function confirmTemplateBrand(): Promise<void> {
  if (creationBrand.value?.status !== 'active') return;
  pendingBrand = creationBrand.value;
  await brandModal.close();
}

function createTemplate() {
  if (!canCreate.value) return;
  const filteredBrand = brandById.value.get(brandId.value);
  if (filteredBrand) {
    open(filteredBrand);
    return;
  }
  creationBrandId.value = undefined;
  brandModal.open();
}

function editTemplate(item: ProductTemplate) {
  const current = brandById.value.get(item.brand_id);
  if (current) open(current, item);
}

function open(current: BrandReference, item?: ProductTemplate) {
  editor.value?.open({
    brandId: current.id,
    brandCode: current.code,
    brandName: current.internal_name,
    mode: 'template',
    readonly:
      current.status !== 'active' ||
      !allows(item ? 'template.edit' : 'template.create'),
    ...(item ? { id: item.id } : {}),
  });
}
</script>

<template>
  <CatalogPage
    :title="$t('content-editor.templateList')"
    :description="$t('content-editor.templateHelp')"
    :brand-loading="workspace.brandLoading.value"
    :brand-error="workspace.brandError.value"
    allow-all-brands
    @retry="workspace.reloadBrands"
  >
    <template #actions>
      <Button
        v-if="allows('template.create')"
        type="primary"
        :disabled="!canCreate"
        @click="createTemplate"
      >
        <template #icon><Plus aria-hidden="true" class="size-4" /></template>
        {{ $t('content-editor.newTemplate') }}
      </Button>
    </template>
    <div class="overflow-hidden rounded-lg border border-border bg-card">
      <form
        class="flex flex-wrap items-center gap-2 p-3"
        @submit.prevent="applySearch"
      >
        <Select
          :aria-label="$t('catalog.brand')"
          :options="brandOptions"
          :value="brandId"
          class="w-36"
          option-filter-prop="label"
          show-search
          @change="changeBrand"
        />
        <Input
          v-model:value="search"
          class="!w-64 max-w-full"
          :maxlength="120"
          :placeholder="$t('content-editor.templateName')"
          allow-clear
          @press-enter.prevent="applySearch"
          @update:value="() => scheduleSearch()"
        >
          <template #prefix
            ><Search class="size-4 text-muted-foreground"
          /></template>
        </Input>
        <Button html-type="submit"
          ><template #icon
            ><Search aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.filter') }}</Button
        >
      </form>
      <Alert
        v-if="data.error.value"
        :message="data.error.value"
        class="m-3"
        type="error"
        show-icon
      >
        <template #action>
          <Button size="small" @click="data.reload()"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          >
        </template>
      </Alert>
      <Skeleton
        v-else-if="data.loading.value && !data.data.value"
        class="p-4"
        active
      />
      <Table
        v-else
        class="catalog-table"
        :columns="columns"
        :row-selection="rowSelection"
        :data-source="data.data.value?.items ?? []"
        :loading="{ spinning: data.loading.value, delay: 200 }"
        :pagination="false"
        :scroll="{ x: 965 }"
        row-key="id"
      >
        <template #emptyText>
          <Empty
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
            :description="$t('catalog.noItems')"
          />
        </template>
        <template #bodyCell="{ column, record, text }">
          <template v-if="column.key === 'brand'">{{
            brandById.get(record.brand_id)?.internal_name ?? '—'
          }}</template>
          <span
            v-else-if="column.dataIndex === 'name'"
            class="break-words font-medium"
            >{{ text }}</span
          >
          <span
            v-else-if="column.dataIndex === 'description'"
            class="break-words"
            >{{ text || '—' }}</span
          >
          <Tag v-else-if="column.key === 'version'" color="blue">{{
            record.version
          }}</Tag>
          <template v-else-if="column.key === 'updated_at'">{{
            displayTime(record.updated_at)
          }}</template>
          <Button
            v-else-if="column.key === 'actions'"
            :disabled="!brandById.has(record.brand_id)"
            type="link"
            size="small"
            @click="editTemplate(record as ProductTemplate)"
            ><template #icon
              ><component
                :is="
                  allows('template.edit') &&
                  brandById.get(record.brand_id)?.status === 'active'
                    ? SquarePen
                    : Eye
                "
                aria-hidden="true"
                class="size-4"
            /></template>
            {{
              $t(
                allows('template.edit') &&
                  brandById.get(record.brand_id)?.status === 'active'
                  ? 'content-editor.editTemplate'
                  : 'catalog.view',
              )
            }}
          </Button>
        </template>
      </Table>
      <CatalogPagination
        v-if="data.data.value"
        :current="page"
        :page-size="size"
        :total="data.data.value.total"
        @change="paginate"
      />
    </div>
    <BrandModal
      :title="$t('content-editor.selectTemplateBrand')"
      :confirm-text="$t('content-editor.newTemplate')"
      :confirm-disabled="creationBrand?.status !== 'active'"
      centered
      class="w-[min(440px,calc(100vw-2rem))]"
    >
      <Form layout="vertical">
        <FormItem :label="$t('catalog.brand')" class="!mb-0" required>
          <Select
            v-model:value="creationBrandId"
            :aria-label="$t('catalog.brand')"
            :options="workspace.modelCreationBrandOptions.value"
            :placeholder="$t('content-editor.selectTemplateBrand')"
            option-filter-prop="label"
            show-search
          />
        </FormItem>
      </Form>
      <template #confirmIcon
        ><Plus aria-hidden="true" class="size-4"
      /></template>
    </BrandModal>
    <ContentEditorDrawer ref="editor" @saved="data.reload()" />
  </CatalogPage>
</template>
