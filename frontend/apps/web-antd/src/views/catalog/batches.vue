<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { CatalogBatch } from '#/api/core/catalog';

import { computed, reactive, ref, useTemplateRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useVbenModal } from '@vben/common-ui';
import {
  Eraser,
  Eye,
  ListPlus,
  Plus,
  QrCode,
  RotateCw,
  Search,
  SlidersHorizontal,
  SquarePen,
} from '@vben/icons';

import {
  Alert,
  Button,
  Checkbox,
  DatePicker,
  Empty,
  Form,
  FormItem,
  Input,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import BatchEditor from './batch-editor.vue';
import BatchQrDialog from './batch-qr-dialog.vue';
import {
  draftStates,
  modelOptions,
  ownerOptions,
  publicationStates,
  variantOptions,
} from './catalog-choices';
import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import CatalogPicker from './catalog-picker.vue';
import { modelLabel } from './model-label';
import ContentEditorDrawer from './content-editor-drawer.vue';
import {
  pageIn,
  pageSizeIn,
  paramText,
  queryValues,
  useCatalogBrand,
  useCatalogLoad,
  useTableSearch,
} from './catalog-state';

const route = useRoute();
const router = useRouter();
const editor = useTemplateRef('editor');
const contentEditor = useTemplateRef('contentEditor');
const qrDialog = useTemplateRef('qrDialog');
const workspace = useCatalogBrand('CatalogBatches', { allowAllBrands: true });
const {
  brand,
  brandError,
  brandLoading,
  brands,
  modelCreationBrandOptions: creationBrandOptions,
} = workspace;
const brandKey = computed(() => paramText(route.query.brand));
const brandById = computed(
  () => new Map(brands.value?.map((item) => [item.id, item])),
);
const brandOptions = computed(() => [
  { label: $t('catalog.allBrands'), value: '' },
  ...(brands.value ?? []).map((item) => ({
    label: item.internal_name,
    value: item.code,
  })),
]);
const missingBrand = computed(
  () => Boolean(brandKey.value) && !brand.value && !brandLoading.value,
);
const { allows } = useStaffPermissions();
const writableSelection = computed(() =>
  brandKey.value
    ? brand.value?.status === 'active'
    : creationBrandOptions.value.some((item) => !item.disabled),
);
const canCreate = computed(
  () => writableSelection.value && allows('batch.create'),
);
const canIntake = computed(() => canCreate.value && allows('batch.import'));
const intakeBrandId = ref<string>();
const intakeBrand = computed(() =>
  brandById.value.get(intakeBrandId.value ?? ''),
);
const [IntakeBrandModal, intakeBrandModal] = useVbenModal({
  onClickOutside() {
    dismissIntakeBrandPicker();
  },
  onClosed() {
    intakeBrandId.value = undefined;
  },
  onConfirm: confirmIntakeBrand,
});
const dismissIntakeBrandPicker = useDialogDismiss({
  close: () => intakeBrandModal.close(),
  isDirty: () => Boolean(intakeBrandId.value),
});
const listQuery = computed(() => ({ ...route.query, brand: brandKey.value }));
const more = ref(false);
const validation = ref('');
const page = computed(() => pageIn(route.query.page));
const pageSize = computed(() => pageSizeIn(route.query.page_size));
const filters = computed(() => {
  const query = route.query;
  const unassigned = paramText(query.unassigned) === 'true';
  return {
    q: paramText(query.q).slice(0, 120),
    model_id: paramText(query.model_id) || undefined,
    variant_id: paramText(query.model_id)
      ? paramText(query.variant_id) || undefined
      : undefined,
    month_from: paramText(query.month_from) || undefined,
    month_to: paramText(query.month_to) || undefined,
    owner_id: unassigned ? undefined : paramText(query.owner_id) || undefined,
    draft_state: paramText(query.draft_state) || undefined,
    published_state: paramText(query.published_state) || undefined,
    publication_job_state: paramText(query.publication_job_state) || undefined,
    usage_class: paramText(query.usage_class) || undefined,
    status: paramText(query.status) || undefined,
    unassigned,
  };
});
const form = reactive({ ...filters.value });
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  if (route.name === 'CatalogBatchesHome') apply();
});
watch(
  filters,
  (applied) => {
    Object.assign(form, applied);
    validation.value = '';
    if (
      applied.published_state ||
      applied.publication_job_state ||
      applied.usage_class ||
      applied.status ||
      applied.unassigned ||
      applied.month_from !== applied.month_to
    )
      more.value = true;
  },
  { immediate: true },
);

const month = computed({
  get: () => (form.month_from === form.month_to ? form.month_from : undefined),
  set: (value) => {
    form.month_from = value || undefined;
    form.month_to = value || undefined;
    applySearch();
  },
});

const key = computed(() =>
  route.name === 'CatalogBatchesHome' &&
  brands.value &&
  !brandError.value &&
  !missingBrand.value
    ? ([
        brand.value?.id,
        { ...filters.value, page: page.value, page_size: pageSize.value },
      ] as const)
    : undefined,
);
const { data, error, loading, reload } = useCatalogLoad(
  key,
  ([brandId, query], signal) => {
    const params = {
      ...query,
      q: query.q || undefined,
      unassigned: query.unassigned || undefined,
    };
    return brandId
      ? catalogApi.batches(brandId, params, signal)
      : catalogApi.allBatches(params, signal);
  },
);
const selectedModelKey = computed(() =>
  brand.value && form.model_id
    ? ([brand.value.id, form.model_id] as const)
    : undefined,
);
const { data: selectedModel } = useCatalogLoad(
  selectedModelKey,
  ([id, model], signal) => catalogApi.modelOption(id, model, signal),
);
const selectedVariantKey = computed(() =>
  selectedModelKey.value && form.variant_id
    ? ([...selectedModelKey.value, form.variant_id] as const)
    : undefined,
);
const { data: selectedVariant } = useCatalogLoad(
  selectedVariantKey,
  ([id, model, variant], signal) =>
    catalogApi.variantOption(id, model, variant, signal),
);
const initialModel = computed(() =>
  selectedModel.value
    ? {
        label: modelLabel(selectedModel.value.brand_model, selectedModel.value.factory_model),
        value: selectedModel.value.id,
      }
    : undefined,
);
const initialVariant = computed(() =>
  selectedVariant.value
    ? {
        label: selectedVariant.value.color_name,
        value: selectedVariant.value.id,
      }
    : undefined,
);
const initialOwner = computed(() => {
  const item = data.value?.items.find(
    (entry) => entry.owner?.id === form.owner_id,
  );
  return item?.owner
    ? { label: item.owner.display_name, value: item.owner.id }
    : undefined;
});

const draftOptions = computed(draftStates);
const publicationOptions = computed(publicationStates);
const usageOptions = computed(() => [
  { label: $t('catalog.production'), value: 'production' },
  { label: $t('catalog.test'), value: 'test' },
]);
const visibilityOptions = computed(() => [
  { label: $t('catalog.active'), value: 'active' },
  { label: $t('catalog.archived'), value: 'archived' },
]);
const { rowSelection } = usePageRowSelection(() => data.value?.items);
const columns = computed<TableColumnsType<CatalogBatch>>(() => [
  { title: $t('catalog.brand'), key: 'brand', width: 125 },
  { title: $t('catalog.batchCode'), dataIndex: 'batch_code', width: 164 },
  { title: $t('catalog.brandModelColor'), key: 'model', width: 178 },
  {
    title: $t('catalog.batchMonth'),
    dataIndex: 'manufacture_month',
    width: 104,
  },
  { title: $t('catalog.batchOwner'), key: 'owner', width: 140 },
  { title: $t('catalog.drafts'), key: 'draft', width: 115 },
  { title: $t('catalog.publishedState'), key: 'publication', width: 115 },
  {
    title: $t('catalog.operations'),
    key: 'action',
    width: 238,
  },
]);

function changeModel(id?: string) {
  form.model_id = id;
  form.variant_id = undefined;
  applySearch();
}

async function loadModels(search: string, signal: AbortSignal) {
  return brand.value ? modelOptions(brand.value.id, search, signal) : [];
}

async function loadVariants(search: string, signal: AbortSignal) {
  return brand.value && form.model_id
    ? variantOptions(brand.value.id, form.model_id, search, signal)
    : [];
}

function allowUnassigned(checked: boolean) {
  form.unassigned = checked;
  if (checked) form.owner_id = undefined;
  applySearch();
}

function changeBrand(value: unknown) {
  if (typeof value !== 'string' || value === brandKey.value) return;
  scheduleSearch.cancel();
  navigate(
    { ...filters.value, q: form.q, model_id: undefined, variant_id: undefined },
    1,
    pageSize.value,
    value,
  );
}

function navigate(
  values: typeof form,
  current: number,
  size: number,
  brandFilter = brandKey.value,
) {
  void router.replace({
    name: 'CatalogBatchesHome',
    query: queryValues({
      ...values,
      brand: brandFilter,
      q: values.q.trim(),
      page: current,
      page_size: size,
    }),
  });
}

function apply(size = pageSize.value) {
  if (form.month_from && form.month_to && form.month_from > form.month_to) {
    validation.value = $t('catalog.monthRangeInvalid');
    return;
  }
  validation.value = '';
  navigate(form, 1, size);
}

function paginate(current: number, size: number) {
  if (form.q.trim() === filters.value.q) {
    navigate(filters.value, current, size);
    return;
  }
  scheduleSearch.cancel();
  apply(size);
}

function reset() {
  scheduleSearch.cancel();
  Object.assign(form, {
    q: '',
    model_id: undefined,
    variant_id: undefined,
    month_from: undefined,
    month_to: undefined,
    owner_id: undefined,
    draft_state: undefined,
    published_state: undefined,
    publication_job_state: undefined,
    usage_class: undefined,
    status: undefined,
    unassigned: false,
  });
  validation.value = '';
  navigate(form, 1, pageSize.value, '');
}

function getDraft(value: CatalogBatch['draft_state']) {
  return draftOptions.value.find((item) => item.value === value);
}

function getPublication(value: CatalogBatch['published_state']) {
  return publicationOptions.value.find((item) => item.value === value);
}

function openIntake() {
  if (!canIntake.value) return;
  if (brand.value) {
    goToIntake(brand.value.code);
    return;
  }
  intakeBrandId.value = undefined;
  intakeBrandModal.open();
}

async function confirmIntakeBrand() {
  const selected = intakeBrand.value;
  if (selected?.status !== 'active') return;
  await intakeBrandModal.close();
  goToIntake(selected.code);
}

function goToIntake(brandCode: string) {
  void router.push({
    name: 'CatalogBatchIntake',
    params: { brandKey: brandCode },
    query: listQuery.value,
  });
}

function onBatchSaved(saved: CatalogBatch, editContent: boolean) {
  const current = brandById.value.get(saved.brand_id);
  if (editContent && current) {
    if (!brand.value || current.id === brand.value.id) {
      reload();
      editScanPage(saved);
    } else {
      void router.push({
        name: 'CatalogBatch',
        params: { brandKey: current.code, batchId: saved.id },
        query: { ...listQuery.value, edit: 'scan' },
      });
    }
    return;
  }
  if (!brand.value || saved.brand_id === brand.value.id) reload();
  else if (current) changeBrand(current.code);
}

function editScanPage(batch: CatalogBatch, event?: MouseEvent) {
  const current = brandById.value.get(batch.brand_id);
  if (!current) return;
  contentEditor.value?.open(
    {
      mode: 'batch',
      id: batch.id,
      brandId: current.id,
      brandCode: current.code,
      brandName: current.internal_name,
      readonly:
        current.status !== 'active' ||
        batch.status !== 'active' ||
        batch.draft_state === 'pending_review',
    },
    event?.currentTarget instanceof HTMLElement
      ? event.currentTarget
      : undefined,
  );
}
</script>

<template>
  <CatalogPage
    :brand-error="brandError"
    :brand-loading="brandLoading"
    :description="$t('catalog.batchDescription')"
    :title="$t('catalog.batches')"
    allow-all-brands
    @retry="workspace.reloadBrands"
  >
    <template #actions>
      <Button v-if="canIntake" @click="openIntake"
        ><template #icon
          ><ListPlus aria-hidden="true" class="size-4" /></template
        >{{ $t('batch-intake.entry') }}</Button
      >
      <Button v-if="canCreate" type="primary" @click="editor?.open()"
        ><template #icon><Plus aria-hidden="true" class="size-4" /></template>
        {{ $t('catalog.createBatch') }}
      </Button>
    </template>
    <Alert
      v-if="missingBrand"
      class="mb-3"
      :message="$t('catalog.brandMissing')"
      show-icon
      type="warning"
    />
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
      <form class="space-y-2 p-3" @submit.prevent="applySearch">
        <div class="flex flex-wrap items-center gap-2">
          <Select
            class="w-36"
            :aria-label="$t('catalog.brand')"
            :options="brandOptions"
            :placeholder="$t('catalog.brand')"
            :value="brand?.code ?? brandKey"
            option-filter-prop="label"
            show-search
            @change="changeBrand"
          />
          <Input
            v-model:value="form.q"
            class="!w-44"
            :aria-label="$t('catalog.batchSearch')"
            :maxlength="120"
            :placeholder="$t('catalog.batchSearch')"
            allow-clear
            @press-enter.prevent="applySearch"
            @update:value="() => scheduleSearch()"
          >
            <template #prefix
              ><Search class="size-4 text-muted-foreground"
            /></template>
          </Input>
          <CatalogPicker
            class="w-28"
            :disabled="!brand"
            :initial="initialModel"
            :label="$t('catalog.model')"
            :load="loadModels"
            :dropdown-match-select-width="false"
            :scope="brand?.id ?? ''"
            :value="form.model_id"
            @update:value="changeModel"
          />
          <CatalogPicker
            v-model:value="form.variant_id"
            class="w-28"
            :disabled="!brand || !form.model_id"
            :initial="initialVariant"
            :label="$t('catalog.color')"
            :load="loadVariants"
            :scope="form.model_id ?? ''"
            @update:value="applySearch"
          />
          <DatePicker
            v-model:value="month"
            class="w-[118px]"
            :aria-label="$t('catalog.batchMonth')"
            :placeholder="$t('catalog.batchMonth')"
            format="YYYY-MM"
            picker="month"
            value-format="YYYY-MM"
          />
          <CatalogPicker
            v-model:value="form.owner_id"
            class="w-28"
            :disabled="form.unassigned"
            :initial="initialOwner"
            :label="$t('catalog.batchOwner')"
            :load="ownerOptions"
            scope="batch-owners"
            @update:value="applySearch"
          />
          <Select
            v-model:value="form.draft_state"
            :aria-label="$t('catalog.statusFilter')"
            class="w-[118px]"
            :options="draftOptions"
            :placeholder="$t('catalog.statusFilter')"
            allow-clear
            @change="applySearch"
          />
          <Button :aria-expanded="more" @click="more = !more"
            ><template #icon
              ><SlidersHorizontal aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.moreFilters') }}</Button
          >
          <Button html-type="submit"
            ><template #icon
              ><Search aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.filter') }}</Button
          >
        </div>
        <div
          v-if="more"
          class="flex flex-wrap items-center gap-2 border-t border-border pt-2"
        >
          <Select
            v-model:value="form.published_state"
            class="w-32"
            :aria-label="$t('catalog.publishedState')"
            :options="publicationOptions"
            :placeholder="$t('catalog.publishedState')"
            allow-clear
            @change="applySearch"
          />
          <Select
            v-model:value="form.publication_job_state"
            class="w-36"
            :aria-label="$t('catalog.publicationJobState')"
            :options="[
              { label: $t('catalog.publishing'), value: 'publishing' },
              { label: $t('catalog.publicationFailed'), value: 'failed' },
            ]"
            :placeholder="$t('catalog.publicationJobState')"
            allow-clear
            @change="applySearch"
          />
          <Select
            v-model:value="form.usage_class"
            class="w-28"
            :aria-label="$t('catalog.usage')"
            :options="usageOptions"
            :placeholder="$t('catalog.usage')"
            allow-clear
            @change="applySearch"
          />
          <Select
            v-model:value="form.status"
            class="w-28"
            :aria-label="$t('catalog.status')"
            :options="visibilityOptions"
            :placeholder="$t('catalog.status')"
            allow-clear
            @change="applySearch"
          />
          <DatePicker
            v-model:value="form.month_from"
            class="w-32"
            :aria-label="$t('catalog.startMonth')"
            :placeholder="$t('catalog.startMonth')"
            format="YYYY-MM"
            picker="month"
            value-format="YYYY-MM"
            @change="applySearch"
          />
          <DatePicker
            v-model:value="form.month_to"
            class="w-32"
            :aria-label="$t('catalog.endMonth')"
            :placeholder="$t('catalog.endMonth')"
            format="YYYY-MM"
            picker="month"
            value-format="YYYY-MM"
            @change="applySearch"
          />
          <Checkbox
            :checked="form.unassigned"
            @update:checked="allowUnassigned"
            >{{ $t('catalog.unassigned') }}</Checkbox
          >
          <Button @click="reset"
            ><template #icon
              ><Eraser aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.clear') }}</Button
          >
        </div>
        <Alert
          v-if="validation"
          :message="validation"
          show-icon
          type="warning"
        />
      </form>
      <Skeleton
        v-if="loading && !data"
        class="px-4 py-4"
        :paragraph="{ rows: 4 }"
        active
      />
      <Table
        v-else-if="data"
        class="catalog-table"
        :columns="columns"
        :row-selection="rowSelection"
        :data-source="data.items"
        :loading="{ spinning: loading, delay: 200 }"
        :pagination="false"
        :scroll="{ x: 1083 }"
        row-key="id"
      >
        <template #emptyText>
          <Empty
            :description="
              $t(
                Object.values(filters).some(Boolean)
                  ? 'catalog.noMatch'
                  : 'catalog.noItems',
              )
            "
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
          />
        </template>
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'brand'">{{
            brandById.get(record.brand_id)?.internal_name ?? '—'
          }}</template>
          <template v-else-if="column.key === 'model'">{{
            [
              record.brand_model,
              ...(record.color_names?.length
                ? record.color_names
                : [record.color_name]),
            ]
              .filter(Boolean)
              .join(' / ')
          }}</template>
          <template v-else-if="column.key === 'owner'">{{
            record.owner?.display_name ?? $t('catalog.unassigned')
          }}</template>
          <Tag
            v-else-if="column.key === 'draft'"
            :color="getDraft(record.draft_state)?.color"
          >
            {{ getDraft(record.draft_state)?.label ?? '—' }}
          </Tag>
          <Tag
            v-else-if="column.key === 'publication'"
            :color="getPublication(record.published_state)?.color"
          >
            {{ getPublication(record.published_state)?.label ?? '—' }}
          </Tag>
          <div
            v-else-if="
              column.key === 'action' && brandById.has(record.brand_id)
            "
            class="flex flex-wrap items-center justify-center gap-x-3 gap-y-1"
          >
            <RouterLink
              class="inline-flex items-center gap-1.5 font-medium text-primary hover:underline"
              :to="{
                name: 'CatalogBatch',
                params: {
                  brandKey: brandById.get(record.brand_id)?.code,
                  batchId: record.id,
                },
                query: listQuery,
              }"
            >
              <Eye aria-hidden="true" class="size-4" />
              {{ $t('catalog.view') }}
            </RouterLink>
            <Button
              v-if="
                allows('batch.content.edit') &&
                brandById.get(record.brand_id)?.status === 'active' &&
                record.status === 'active' &&
                record.draft_state !== 'pending_review'
              "
              size="small"
              type="link"
              class="!p-0"
              @click="editScanPage(record as CatalogBatch, $event)"
              ><template #icon
                ><SquarePen aria-hidden="true" class="size-4"
              /></template>
              {{ $t('content-editor.batchEdit') }}
            </Button>
            <Button
              aria-haspopup="dialog"
              size="small"
              type="link"
              class="!p-0"
              @click="qrDialog?.open(record.id)"
            >
              <template #icon
                ><QrCode aria-hidden="true" class="size-4"
              /></template>
              {{ $t('qr.batchQr') }}
            </Button>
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
    <IntakeBrandModal
      :title="$t('catalog.chooseIntakeBrand')"
      :confirm-text="$t('batch-intake.entry')"
      :confirm-disabled="intakeBrand?.status !== 'active'"
      class="w-[min(440px,calc(100vw-2rem))]"
    >
      <Form layout="vertical">
        <FormItem :label="$t('catalog.brand')" class="!mb-0" required>
          <Select
            v-model:value="intakeBrandId"
            :aria-label="$t('catalog.brand')"
            :options="creationBrandOptions"
            :placeholder="$t('catalog.brand')"
            option-filter-prop="label"
            show-search
          />
        </FormItem>
      </Form>
      <template #confirmIcon>
        <ListPlus aria-hidden="true" class="size-4" />
      </template>
    </IntakeBrandModal>
    <BatchEditor
      ref="editor"
      :brand="brand"
      :creation-brand-options="creationBrandOptions"
      @saved="onBatchSaved"
    />
    <ContentEditorDrawer ref="contentEditor" @saved="reload" />
    <BatchQrDialog ref="qrDialog" />
  </CatalogPage>
</template>
