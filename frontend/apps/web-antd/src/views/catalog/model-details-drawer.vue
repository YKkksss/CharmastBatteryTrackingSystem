<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { CatalogBatch, CatalogVariant } from '#/api/core/catalog';

import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue';
import { useRouter } from 'vue-router';

import { useVbenDrawer } from '@vben/common-ui';
import {
  Download,
  Eye,
  List,
  Plus,
  RotateCw,
  Search,
  SquarePen,
} from '@vben/icons';

import {
  Alert,
  Button,
  Empty,
  Input,
  Skeleton,
  Table,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { getBrandApi } from '#/api/core/brands';
import { catalogApi } from '#/api/core/catalog';
import { contentApi } from '#/api/core/product-content';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { $t } from '#/locales';

import BatchEditor from './batch-editor.vue';
import CatalogPagination from './catalog-pagination.vue';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';
import ContentEditorDrawer from './content-editor-drawer.vue';
import IdentityEditor from './identity-editor.vue';
import ModelBatchTable from './model-batch-table.vue';
import { useCatalogLoad, useTableSearch } from './catalog-state';

const emit = defineEmits<{ change: [] }>();
const router = useRouter();
const variantEditor = useTemplateRef('variantEditor');
const batchEditor = useTemplateRef('batchEditor');
const batchTable = useTemplateRef('batchTable');
const scanEditor = useTemplateRef('scanEditor');
const selection = shallowRef<readonly [brandId: string, modelId: string]>();
const createdBatch = shallowRef<CatalogBatch>();
const selectedBatchId = ref('');
const activeTab = ref('batches');
const page = ref(1);
const pageSize = ref(20);
const term = ref('');
const search = ref('');
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(filter);
let trigger: HTMLElement | undefined;

const closeGuard = {
  isDirty: () => bindingChanged.value || scanEditor.value?.changed === true,
  isBusy: () => binding.saving.value || scanEditor.value?.busy === true,
};
const dismiss = useDialogDismiss({ ...closeGuard, close: closeDetails });
const showRelatedBatches = useDialogDismiss({
  ...closeGuard,
  close: openBatches,
});
const showCreatedBatch = useDialogDismiss({
  ...closeGuard,
  close: () => openCreatedBatch(),
});
const editCreatedBatch = useDialogDismiss({
  ...closeGuard,
  close: () => openCreatedBatch(true),
});
const showBatch = useDialogDismiss({
  ...closeGuard,
  close: () => openBatch(selectedBatchId.value),
});

const [Drawer, drawerApi] = useVbenDrawer({
  onBeforeClose: () => !closeGuard.isBusy(),
  onCancel: dismiss,
  onClickOutside: dismiss,
  onClosed() {
    scheduleSearch.cancel();
    scanEditor.value?.clear();
    selection.value = undefined;
    createdBatch.value = undefined;
    if (trigger?.isConnected && trigger.getClientRects().length) {
      trigger.focus({ preventScroll: true });
    }
    trigger = undefined;
  },
});

const {
  data: details,
  error: detailsError,
  loading: detailsLoading,
  reload: reloadDetails,
} = useCatalogLoad(selection, async ([brandId, modelId], signal) => {
  const [brand, model] = await Promise.all([
    getBrandApi(brandId, signal),
    catalogApi.model(brandId, modelId, signal),
  ]);
  return { brand, model };
});
const brand = computed(() => details.value?.brand);
const model = computed(() => details.value?.model);
const selectedTemplate = ref<string>();
const binding = useCatalogEditor();
const existingTemplate = computed(() => {
  const item = model.value;
  return item?.product_template_id
    ? {
        label: item.product_template_name ?? item.product_template_id,
        value: item.product_template_id,
      }
    : undefined;
});
watch(model, (current, previous) => {
  if (current) scanEditor.value?.updateModel(current);
  if (
    current?.id !== previous?.id ||
    current?.product_template_id !== previous?.product_template_id
  ) {
    selectedTemplate.value = current?.product_template_id ?? undefined;
  }
  if (current?.version !== previous?.version || current?.id !== previous?.id)
    binding.reset();
});
const canEdit = computed(
  () => brand.value?.status === 'active' && model.value?.status === 'active',
);
const bindingChanged = computed(
  () =>
    (selectedTemplate.value ?? null) !==
    (model.value?.product_template_id ?? null),
);
watch(scanEditor, (editor) => {
  const current = details.value;
  if (!editor || !current) return;
  editor.open({
    mode: 'model',
    id: current.model.id,
    brandCode: current.brand.code,
    brandId: current.brand.id,
    brandName: current.brand.internal_name,
    readonly: !canEdit.value,
  });
});
const tableKey = computed(() =>
  selection.value
    ? ([selection.value, term.value, page.value, pageSize.value] as const)
    : undefined,
);
const {
  data: variants,
  error: variantsError,
  loading: variantsLoading,
  reload: reloadVariants,
} = useCatalogLoad(tableKey, ([[brandId, modelId], q, current, size], signal) =>
  catalogApi.variants(
    brandId,
    modelId,
    { q: q || undefined, page: current, page_size: size },
    signal,
  ),
);
const { rowSelection } = usePageRowSelection(() => variants.value?.items);
const columns = computed<TableColumnsType<CatalogVariant>>(() => [
  { title: $t('catalog.colorName'), dataIndex: 'color_name', width: 140 },
  { title: $t('catalog.colorKey'), dataIndex: 'color_key', width: 320 },
  { title: $t('catalog.relatedBatches'), dataIndex: 'batch_count', width: 84 },
  { title: $t('catalog.status'), key: 'status', width: 90 },
  { title: $t('catalog.operations'), key: 'action', width: 216 },
]);

function open(brandId: string, modelId: string, opener?: HTMLElement) {
  trigger = opener;
  selection.value = [brandId, modelId];
  createdBatch.value = undefined;
  activeTab.value = 'batches';
  page.value = 1;
  pageSize.value = 20;
  term.value = '';
  search.value = '';
  drawerApi.open();
}

function filter() {
  term.value = search.value.trim();
  page.value = 1;
}

function paginate(current: number, size: number) {
  pageSize.value = size;
  if (search.value.trim() !== term.value) applySearch();
  else page.value = current;
}

async function openBatches() {
  const current = details.value;
  if (!current) return;
  const failure = await router.push({
    name: 'CatalogBatches',
    params: { brandKey: current.brand.code },
    query: { model_id: current.model.id },
  });
  if (!failure) {
    trigger = undefined;
    await drawerApi.close();
  }
}

async function closeDetails() {
  await drawerApi.close();
}

function onModelSaved() {
  reloadDetails();
  emit('change');
}

function onScanPageSaved() {
  selectedTemplate.value = model.value?.product_template_id ?? undefined;
  onModelSaved();
}

async function saveTemplateBinding() {
  const current = details.value;
  const editor = scanEditor.value;
  if (!current || !editor || !canEdit.value || closeGuard.isBusy()) return;
  if (editor.changed && !(await editor.confirmDiscard())) return;
  await binding.persist(
    () =>
      contentApi.bind(
        current.brand.id,
        current.model,
        selectedTemplate.value ?? null,
      ),
    (saved) => {
      details.value = { ...current, model: saved };
      void editor.reload(true);
      emit('change');
    },
  );
}

async function reloadTemplateSource() {
  const editor = scanEditor.value;
  if (!editor || closeGuard.isBusy()) return;
  if (editor.changed && !(await editor.confirmDiscard())) return;
  selectedTemplate.value = model.value?.product_template_id ?? undefined;
  reloadDetails();
  void editor.reload(true);
}

function onVariantSaved() {
  reloadVariants();
  onModelSaved();
}

function editVariant(id: string) {
  const variant = variants.value?.items.find((item) => item.id === id);
  if (variant) variantEditor.value?.open(variant);
}

function createBatch(variantId?: string) {
  const current = details.value;
  const variant = variants.value?.items.find((item) => item.id === variantId);
  if (!current || !canEdit.value || (variantId && !variant)) return;
  batchEditor.value?.openForModel(current.brand, current.model, variant);
}

function onBatchSaved(batch: CatalogBatch, editContent: boolean) {
  createdBatch.value = batch;
  activeTab.value = 'batches';
  batchTable.value?.reload();
  reloadVariants();
  if (editContent) editCreatedBatch();
}

function viewBatch(batchId: string) {
  selectedBatchId.value = batchId;
  showBatch();
}

async function openCreatedBatch(editContent = false) {
  const batch = createdBatch.value;
  if (batch) await openBatch(batch.id, editContent);
}

async function openBatch(batchId: string, editContent = false) {
  const current = details.value;
  if (!current) return;
  const failure = await router.push({
    name: 'CatalogBatch',
    params: { brandKey: current.brand.code, batchId },
    query: editContent ? { edit: 'scan' } : undefined,
  });
  if (!failure) {
    trigger = undefined;
    await drawerApi.close();
  }
}

defineExpose({ open });
</script>

<template>
  <Drawer
    class="max-w-full"
    :class="activeTab === 'scan' ? 'w-[1570px]' : 'w-[960px]'"
    placement="right"
    close-icon-placement="right"
    open-auto-focus
    :show-confirm-button="false"
    :z-index="990"
    :cancel-text="$t('catalog.closeDetails')"
    content-class="px-4 py-5 sm:px-6"
    :title="$t('catalog.modelDetail')"
  >
    <Alert v-if="detailsError" :message="detailsError" show-icon type="error">
      <template #action>
        <Button size="small" @click="reloadDetails"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Skeleton v-else-if="detailsLoading && !details" active />
    <template v-else-if="model && brand">
      <section
        class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted/45 px-5 py-4"
      >
        <div class="min-w-0">
          <p class="break-words text-sm text-muted-foreground">
            {{ brand.internal_name }}
          </p>
          <h2 class="mt-1 break-words text-xl font-semibold">
            {{ model.brand_model }}
          </h2>
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <span class="text-sm text-muted-foreground">{{
            $t('catalog.variantsCount', { count: model.variant_count })
          }}</span>
          <Tag :color="canEdit ? 'blue' : undefined" class="!m-0">
            {{ $t(canEdit ? 'catalog.active' : 'catalog.archivedReadonly') }}
          </Tag>
        </div>
      </section>
      <Tabs
        v-model:active-key="activeTab"
        :destroy-inactive-tab-pane="false"
        class="mt-3"
      >
        <TabPane key="batches" :tab="$t('catalog.batchManagement')">
          <Alert
            v-if="createdBatch"
            class="mb-3"
            :message="$t('catalog.batchSaved')"
            show-icon
            type="success"
          >
            <template #description>
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="min-w-0 break-words">{{
                  createdBatch.batch_code
                }}</span>
                <Button size="small" @click="showCreatedBatch">
                  <template #icon
                    ><Eye aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('catalog.batchDetail') }}
                </Button>
              </div>
            </template>
          </Alert>
          <ModelBatchTable
            :key="model.id"
            ref="batchTable"
            :brand-id="brand.id"
            :model-id="model.id"
            :can-edit="canEdit"
            @create="createBatch()"
            @edit="batchEditor?.open($event)"
            @qr-generated="reloadDetails"
            @view="viewBatch"
          />
        </TabPane>
        <TabPane key="colors" :tab="$t('catalog.colorList')">
          <section
            class="overflow-hidden rounded-lg border border-border bg-card"
          >
            <header
              class="flex flex-wrap items-center justify-between gap-3 p-3"
            >
              <form
                class="flex flex-wrap items-center gap-2"
                @submit.prevent="applySearch"
              >
                <Input
                  v-model:value="search"
                  class="!w-56"
                  :aria-label="$t('catalog.colorSearch')"
                  :maxlength="120"
                  :placeholder="$t('catalog.colorSearch')"
                  allow-clear
                  @press-enter.prevent="applySearch"
                  @update:value="() => scheduleSearch()"
                >
                  <template #prefix>
                    <Search class="size-4 text-muted-foreground" />
                  </template>
                </Input>
                <Button html-type="submit"
                  ><template #icon
                    ><Search aria-hidden="true" class="size-4" /></template
                  >{{ $t('catalog.filter') }}</Button
                >
              </form>
              <Button
                v-if="canEdit"
                type="primary"
                @click="variantEditor?.open()"
              >
                <template #icon><Plus class="size-4" /></template>
                {{ $t('catalog.addColor') }}
              </Button>
            </header>
            <Alert
              v-if="variantsError"
              class="m-3"
              :message="variantsError"
              show-icon
              type="error"
            >
              <template #action>
                <Button size="small" @click="reloadVariants"
                  ><template #icon
                    ><RotateCw aria-hidden="true" class="size-4" /></template
                  >{{ $t('catalog.reload') }}</Button
                >
              </template>
            </Alert>
            <Skeleton
              v-else-if="variantsLoading && !variants"
              class="p-4"
              :paragraph="{ rows: 3 }"
              active
            />
            <Table
              v-else-if="variants"
              class="model-variant-table"
              :columns="columns"
              :row-selection="rowSelection"
              :data-source="variants.items"
              :loading="{ spinning: variantsLoading, delay: 200 }"
              :pagination="false"
              :scroll="{ x: 890 }"
              row-key="id"
              size="middle"
              table-layout="fixed"
            >
              <template #emptyText>
                <Empty
                  :description="
                    $t(term ? 'catalog.noMatch' : 'catalog.noItems')
                  "
                  :image="Empty.PRESENTED_IMAGE_SIMPLE"
                />
              </template>
              <template #bodyCell="{ column, record }">
                <Tag
                  v-if="column.key === 'status'"
                  :color="record.status === 'active' ? 'blue' : undefined"
                >
                  {{
                    $t(
                      record.status === 'active'
                        ? 'catalog.active'
                        : 'catalog.archived',
                    )
                  }}
                </Tag>
                <div
                  v-else-if="
                    column.key === 'action' &&
                    canEdit &&
                    record.status === 'active'
                  "
                  class="flex flex-wrap items-center gap-x-2 gap-y-1"
                >
                  <Button
                    type="link"
                    size="small"
                    @click="createBatch(record.id)"
                  >
                    <template #icon>
                      <Plus aria-hidden="true" class="size-4" />
                    </template>
                    {{ $t('catalog.createBatch') }}
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    @click="editVariant(record.id)"
                  >
                    <template #icon>
                      <SquarePen aria-hidden="true" class="size-4" />
                    </template>
                    {{ $t('catalog.editColor') }}
                  </Button>
                </div>
              </template>
            </Table>
            <CatalogPagination
              v-if="variants"
              :current="page"
              :page-size="pageSize"
              :total="variants.total"
              @change="paginate"
            />
          </section>
        </TabPane>
        <TabPane key="scan" :tab="$t('content-editor.scanPage')">
          <div :inert="binding.saving.value">
            <ContentEditorDrawer
              :key="model.id"
              ref="scanEditor"
              embedded
              @saved="onScanPageSaved"
            >
              <template #model-source="{ hasSavedContent }">
                <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <span class="font-medium">
                    {{
                      $t(
                        hasSavedContent
                          ? 'content-editor.modelContentSource'
                          : 'content-editor.modelInitialSource',
                      )
                    }}
                  </span>
                  <span v-if="hasSavedContent" class="text-muted-foreground">
                    {{ $t('content-editor.savedModelContent') }}
                  </span>
                  <template v-else>
                    <CatalogPicker
                      v-model:value="selectedTemplate"
                      class="w-60 max-w-full"
                      :initial="existingTemplate"
                      :disabled="
                        !canEdit || closeGuard.isBusy() || binding.stale.value
                      "
                      :label="$t('content-editor.chooseTemplate')"
                      :load="
                        (q, signal) =>
                          contentApi.templateOptions(brand!.id, q, signal)
                      "
                      :scope="brand.id"
                    />
                    <Button
                      v-if="canEdit"
                      :loading="binding.saving.value"
                      :disabled="
                        closeGuard.isBusy() ||
                        binding.stale.value ||
                        !bindingChanged
                      "
                      @click="saveTemplateBinding"
                    >
                      <template #icon>
                        <component
                          :is="selectedTemplate ? Download : RotateCw"
                          aria-hidden="true"
                          class="size-4"
                        />
                      </template>
                      {{
                        $t(
                          selectedTemplate || !existingTemplate
                            ? 'content-editor.applyTemplate'
                            : 'content-editor.clearTemplate',
                        )
                      }}
                    </Button>
                  </template>
                </div>
                <Alert
                  v-if="binding.error.value"
                  :message="binding.error.value"
                  show-icon
                  type="warning"
                >
                  <template v-if="binding.stale.value" #action>
                    <Button size="small" @click="reloadTemplateSource">
                      <template #icon>
                        <RotateCw aria-hidden="true" class="size-4" />
                      </template>
                      {{ $t('catalog.reload') }}
                    </Button>
                  </template>
                </Alert>
              </template>
            </ContentEditorDrawer>
          </div>
        </TabPane>
      </Tabs>
      <IdentityEditor
        :key="`color-${model.id}`"
        ref="variantEditor"
        :brand="brand"
        :model="model"
        @saved="onVariantSaved"
      />
      <BatchEditor ref="batchEditor" :brand="brand" @saved="onBatchSaved" />
    </template>
    <template #prepend-footer>
      <Button
        v-if="model"
        :disabled="closeGuard.isBusy()"
        @click="showRelatedBatches"
        ><template #icon><List aria-hidden="true" class="size-4" /></template
        >{{ $t('catalog.relatedBatches') }}</Button
      >
    </template>
  </Drawer>
</template>

<style scoped>
.model-variant-table :deep(.ant-table-cell) {
  overflow-wrap: anywhere;
}
</style>
