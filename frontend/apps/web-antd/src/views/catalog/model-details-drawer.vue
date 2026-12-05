<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { CatalogVariant } from '#/api/core/catalog';

import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue';
import { useRouter } from 'vue-router';

import { useVbenDrawer } from '@vben/common-ui';
import { List, Plus, RotateCw, Save, Search, SquarePen } from '@vben/icons';

import {
  Alert,
  Button,
  Card,
  Descriptions,
  DescriptionsItem,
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
import ReadonlyValue from '#/components/readonly-value.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import CatalogPagination from './catalog-pagination.vue';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';
import IdentityEditor from './identity-editor.vue';
import ModelDefaultEditor from './model-default-editor.vue';
import {
  basicFields,
  displayTime,
  useCatalogLoad,
  useTableSearch,
} from './catalog-state';

const emit = defineEmits<{ change: [] }>();
const router = useRouter();
const modelEditor = useTemplateRef('modelEditor');
const variantEditor = useTemplateRef('variantEditor');
const defaultsEditor = useTemplateRef('defaultsEditor');
const selection = shallowRef<readonly [brandId: string, modelId: string]>();
const activeTab = ref('colors');
const page = ref(1);
const pageSize = ref(20);
const term = ref('');
const search = ref('');
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(filter);
let trigger: HTMLElement | undefined;

const dismissOutside = useDialogDismiss({
  isDirty: () => bindingChanged.value,
  isBusy: () => binding.saving.value,
  close: closeDetails,
  save: saveBindingAndClose,
});

const [Drawer, drawerApi] = useVbenDrawer({
  onClickOutside: dismissOutside,
  onClosed() {
    scheduleSearch.cancel();
    selection.value = undefined;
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
const {
  data: defaults,
  error: defaultsError,
  loading: defaultsLoading,
  reload: reloadDefaults,
} = useCatalogLoad(selection, ([brandId, modelId], signal) =>
  catalogApi.modelDefaults(brandId, modelId, signal),
);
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
watch(model, (current) => {
  selectedTemplate.value = current?.product_template_id ?? undefined;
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
const defaultRows = computed(() =>
  basicFields.flatMap((field) => {
    const value = defaults.value?.basic_info[field];
    return value ? [{ field, value }] : [];
  }),
);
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
const columns = computed<TableColumnsType<CatalogVariant>>(() => [
  { title: $t('catalog.colorName'), dataIndex: 'color_name', width: 160 },
  { title: $t('catalog.colorKey'), dataIndex: 'color_key', width: 165 },
  { title: $t('catalog.relatedBatches'), dataIndex: 'batch_count', width: 100 },
  { title: $t('catalog.status'), key: 'status', width: 90 },
  { title: $t('catalog.operations'), key: 'action', width: 105 },
]);

function open(brandId: string, modelId: string, opener?: HTMLElement) {
  trigger = opener;
  selection.value = [brandId, modelId];
  activeTab.value = 'colors';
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

async function saveBindingAndClose() {
  await saveTemplateBinding();
  if (!bindingChanged.value) await closeDetails();
}

function onModelSaved() {
  reloadDetails();
  emit('change');
}

async function templateOptions(
  brandId: string,
  q: string,
  signal: AbortSignal,
) {
  const result = await contentApi.templates(brandId, q, 1, 50, signal);
  return result.items.map((item) => ({ label: item.name, value: item.id }));
}

async function saveTemplateBinding() {
  const current = details.value;
  if (!current || !canEdit.value) return;
  await binding.persist(
    () =>
      contentApi.bind(
        current.brand.id,
        current.model,
        selectedTemplate.value ?? null,
      ),
    (saved) => {
      details.value = { ...current, model: saved };
      emit('change');
    },
  );
}

function onVariantSaved() {
  reloadVariants();
  onModelSaved();
}

function editVariant(id: string) {
  const variant = variants.value?.items.find((item) => item.id === id);
  if (variant) variantEditor.value?.open(variant);
}

defineExpose({ open });
</script>

<template>
  <Drawer
    class="w-[960px] max-w-full"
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
      <Tabs v-model:active-key="activeTab" class="mt-3">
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
              :data-source="variants.items"
              :loading="{ spinning: variantsLoading, delay: 200 }"
              :pagination="false"
              :scroll="{ x: 620 }"
              row-key="id"
              size="middle"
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
                <Button
                  v-else-if="
                    column.key === 'action' &&
                    canEdit &&
                    record.status === 'active'
                  "
                  type="link"
                  size="small"
                  @click="editVariant(record.id)"
                  ><template #icon
                    ><SquarePen aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('catalog.editColor') }}
                </Button>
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
        <TabPane key="identity" :tab="$t('catalog.modelIdentity')">
          <Card
            size="small"
            :title="$t('catalog.modelIdentity')"
            class="dialog-form-section"
          >
            <template v-if="canEdit" #extra>
              <Button @click="modelEditor?.open(model)"
                ><template #icon
                  ><SquarePen aria-hidden="true" class="size-4" /></template
                >{{ $t('catalog.editModel') }}</Button
              >
            </template>
            <Descriptions
              :column="{ xs: 1, sm: 2 }"
              class="readonly-descriptions"
              layout="vertical"
              size="small"
            >
              <DescriptionsItem
                v-for="{ key, value } in [
                  { key: 'factoryModel', value: model.factory_model },
                  { key: 'brandModel', value: model.brand_model },
                  { key: 'modelKey', value: model.model_key },
                  {
                    key: 'recentChange',
                    value: `${model.updated_by_name ?? '—'} · ${displayTime(model.updated_at)}`,
                  },
                ]"
                :key="key"
                :label="$t(`catalog.${key}`)"
              >
                <ReadonlyValue :label="$t(`catalog.${key}`)" :value="value" />
              </DescriptionsItem>
            </Descriptions>
          </Card>
        </TabPane>
        <TabPane key="defaults" :tab="$t('catalog.modelDefaults')">
          <Card
            size="small"
            :title="$t('content-editor.defaultTemplate')"
            class="dialog-form-section mb-4"
          >
            <p class="mb-3 text-sm text-muted-foreground">
              {{ $t('content-editor.defaultHelp') }}
            </p>
            <Alert
              v-if="binding.error.value"
              show-icon
              type="warning"
              :message="binding.error.value"
              class="mb-3"
            >
              <template v-if="binding.stale.value" #action
                ><Button size="small" @click="reloadDetails"
                  ><template #icon
                    ><RotateCw aria-hidden="true" class="size-4" /></template
                  >{{ $t('catalog.reload') }}</Button
                ></template
              >
            </Alert>
            <div class="flex flex-wrap items-center gap-3">
              <CatalogPicker
                v-model:value="selectedTemplate"
                class="min-w-60"
                :initial="existingTemplate"
                :disabled="
                  !canEdit || binding.saving.value || binding.stale.value
                "
                :label="$t('content-editor.chooseTemplate')"
                :load="(q, signal) => templateOptions(brand!.id, q, signal)"
                :scope="brand.id"
              />
              <Button
                v-if="canEdit"
                type="primary"
                :loading="binding.saving.value"
                :disabled="binding.stale.value || !bindingChanged"
                @click="saveTemplateBinding"
                ><template #icon
                  ><Save aria-hidden="true" class="size-4"
                /></template>
                {{ $t('catalog.saveDraft') }}
              </Button>
            </div>
          </Card>
          <Card
            size="small"
            :title="$t('catalog.defaultVersions')"
            class="dialog-form-section"
          >
            <template v-if="canEdit" #extra>
              <Button @click="defaultsEditor?.open()"
                ><template #icon
                  ><SquarePen aria-hidden="true" class="size-4" /></template
                >{{ $t('catalog.editModelDefaults') }}</Button
              >
            </template>
            <Alert
              v-if="defaultsError"
              :message="defaultsError"
              show-icon
              type="error"
            >
              <template #action>
                <Button size="small" @click="reloadDefaults"
                  ><template #icon
                    ><RotateCw aria-hidden="true" class="size-4" /></template
                  >{{ $t('catalog.reload') }}</Button
                >
              </template>
            </Alert>
            <Skeleton
              v-else-if="defaultsLoading && !defaults"
              :paragraph="false"
              active
            />
            <Descriptions
              v-else-if="defaults"
              :column="{ xs: 1, sm: 3 }"
              class="readonly-descriptions"
              layout="vertical"
              size="small"
            >
              <DescriptionsItem
                v-for="{ key, value } in [
                  { key: 'modelDefaultVersion', value: defaults.version },
                  {
                    key: 'adoptedVersion',
                    value:
                      defaults.adopted_version ??
                      $t('catalog.noAdoptedVersion'),
                  },
                  {
                    key: 'inherit',
                    value: `${$t('catalog.brandTemplate')} · ${brand.internal_name}`,
                  },
                ]"
                :key="key"
                :label="$t(`catalog.${key}`)"
              >
                <ReadonlyValue :label="$t(`catalog.${key}`)" :value="value" />
              </DescriptionsItem>
            </Descriptions>
          </Card>
          <Card
            v-if="defaultRows.length"
            size="small"
            :title="$t('catalog.modelDefaults')"
            class="dialog-form-section mt-4"
          >
            <Descriptions
              :column="{ xs: 1, sm: 2 }"
              class="readonly-descriptions"
              layout="vertical"
              size="small"
            >
              <DescriptionsItem
                v-for="{ field, value } in defaultRows"
                :key="field"
                :label="$t(`catalog.${field}`)"
              >
                <ReadonlyValue :label="$t(`catalog.${field}`)" :value="value" />
              </DescriptionsItem>
            </Descriptions>
          </Card>
        </TabPane>
      </Tabs>
      <IdentityEditor
        :key="`model-${model.id}`"
        ref="modelEditor"
        :brand="brand"
        @saved="onModelSaved"
      />
      <IdentityEditor
        :key="`color-${model.id}`"
        ref="variantEditor"
        :brand="brand"
        :model="model"
        @saved="onVariantSaved"
      />
      <ModelDefaultEditor
        v-if="canEdit"
        :key="model.id"
        ref="defaultsEditor"
        :brand-id="brand.id"
        :model="model"
        @saved="reloadDefaults"
      />
    </template>
    <template #prepend-footer>
      <Button v-if="model" @click="openBatches"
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
