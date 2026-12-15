<script lang="ts" setup>
import { usePendingRequests } from '../management-requests/use-pending';
import RequestDialog from '../management-requests/create-dialog.vue';
import type { TableColumnsType } from 'ant-design-vue';

import type { CatalogModel } from '#/api/core/catalog';

import { computed, h, ref, shallowRef, useTemplateRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useVbenModal } from '@vben/common-ui';
import {
  Copy,
  Download,
  Eraser,
  Eye,
  Plus,
  RotateCw,
  Search,
  SquarePen,
  Trash2,
  Upload,
  X,
} from '@vben/icons';
import { useUserStore } from '@vben/stores';

import {
  Alert,
  Button,
  Empty,
  Input,
  message,
  Modal,
  Select,
  Skeleton,
  Table,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import BulkExchangeDialog from './bulk-exchange-dialog.vue';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import IdentityEditor from './identity-editor.vue';
import ModelDetailsDrawer from './model-details-drawer.vue';
import ModelImportDialog from './model-import-dialog.vue';
import ModelQuickImportDialog from './model-quick-import-dialog.vue';
import {
  displayTime,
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
const userStore = useUserStore();
const { administrator: canDelete, allows } = useStaffPermissions();
const accountId = computed(() => userStore.userInfo?.userId);
const { targets, refresh: refreshPending } = usePendingRequests();
const deleteTarget = shallowRef<CatalogModel>();
const deleting = ref(false);
const deleteError = ref('');
watch(accountId, () => (deleteTarget.value = undefined));

const editor = useTemplateRef('editor');
const modelDetails = useTemplateRef('modelDetails');
const modelImport = useTemplateRef('modelImport');
const modelQuickImport = useTemplateRef('modelQuickImport');
const bulkExchange = useTemplateRef('bulkExchange');
watch(accountId, () => bulkExchange.value?.close());
const workspace = useCatalogBrand('CatalogModels', { allowAllBrands: true });
const { brand, brandError, brandLoading, brands, modelCreationBrandOptions } =
  workspace;
const brandKey = computed(() => paramText(route.query.brand));
const allBrands = computed(() => !brandKey.value);
const missingBrand = computed(
  () =>
    !allBrands.value &&
    !brand.value &&
    !brandLoading.value &&
    !brandError.value,
);
const brandOptions = computed(() => [
  { label: $t('catalog.allBrands'), value: '' },
  ...(brands.value ?? []).map((item) => ({
    label: item.internal_name,
    value: item.code,
  })),
]);
const writableSelection = computed(
  () =>
    !brandLoading.value &&
    !brandError.value &&
    (allBrands.value
      ? modelCreationBrandOptions.value.some((option) => !option.disabled)
      : brand.value?.status === 'active'),
);
const canCreate = computed(
  () => allows('model.create') && writableSelection.value,
);
const canImport = computed(
  () => allows('model.import') && writableSelection.value,
);
const canEdit = computed(
  () =>
    allows('model.edit') ||
    allows('model.content.edit') ||
    allows('variant.create') ||
    allows('variant.edit') ||
    allows('batch.create'),
);
const writableBrands = computed(
  () =>
    new Set(
      brands.value
        ?.filter((item) => item.status === 'active')
        .map((item) => item.id),
    ),
);
const copySource = shallowRef<{ model: CatalogModel; opener?: HTMLElement }>();
const canCopy = computed(() =>
  allows('model.copy', 'model.create', 'model.content.edit'),
);
const copyEditor = useCatalogEditor();
let copiedModel: CatalogModel | undefined;
const [CopyModal, copyModalApi] = useVbenModal({
  onBeforeClose: () => !copyEditor.saving.value,
  onConfirm: confirmCopy,
  onClosed() {
    const opener = copySource.value?.opener;
    const copied = copiedModel;
    copySource.value = undefined;
    copiedModel = undefined;
    copyEditor.reset();
    if (copied && route.name === 'CatalogModelsHome') {
      modelDetails.value?.open(copied.brand_id, copied.id, opener);
    }
  },
});
const status = computed(() => paramText(route.query.status));
const page = computed(() => pageIn(route.query.page));
const pageSize = computed(() => pageSizeIn(route.query.page_size));
const appliedSearch = computed(() => paramText(route.query.q).slice(0, 120));
const search = ref('');
watch(appliedSearch, (value) => (search.value = value), { immediate: true });
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  if (route.name === 'CatalogModelsHome') navigate(search.value, status.value);
});
watch(
  [modelDetails, brand, () => paramText(route.query.model)],
  ([drawer, selectedBrand, modelId]) => {
    if (
      route.name !== 'CatalogModelsHome' ||
      !drawer ||
      !selectedBrand ||
      !modelId
    ) {
      return;
    }
    drawer.open(selectedBrand.id, modelId);
    const query = { ...route.query };
    delete query.model;
    void router.replace({ name: 'CatalogModelsHome', query, hash: route.hash });
  },
  { flush: 'post', immediate: true },
);
const key = computed(() =>
  !brandLoading.value && !brandError.value && !missingBrand.value
    ? ([
        brand.value?.id,
        appliedSearch.value,
        status.value,
        page.value,
        pageSize.value,
      ] as const)
    : undefined,
);
const { data, error, loading, reload } = useCatalogLoad(
  key,
  ([id, q, state, current, size], signal) => {
    const params = {
      q: q || undefined,
      status: state || undefined,
      page: current,
      page_size: size,
    };
    return id
      ? catalogApi.models(id, params, signal)
      : catalogApi.allModels(params, signal);
  },
);
const { rowSelection } = usePageRowSelection(() => data.value?.items);
const columns = computed<TableColumnsType<CatalogModel>>(() => [
  { title: $t('catalog.brand'), dataIndex: 'brand_name', width: 100 },
  { title: $t('catalog.brandModel'), dataIndex: 'brand_model', width: 140 },
  { title: $t('catalog.factoryModel'), dataIndex: 'factory_model', width: 112 },
  { title: $t('catalog.color'), key: 'colors', width: 125 },
  { title: $t('catalog.lastModifiedAt'), key: 'updated_at', width: 143 },
  { title: $t('catalog.lastModifiedBy'), key: 'updated_by', width: 105 },
  { title: $t('catalog.operations'), key: 'action', width: 285 },
]);
const states = computed(() => [
  { value: 'active', label: $t('catalog.active') },
  { value: 'archived', label: $t('catalog.archived') },
]);

function navigate(
  q: string,
  state: string,
  current = 1,
  size = pageSize.value,
  selectedBrand = brandKey.value,
) {
  scheduleSearch.cancel();
  const term = q.trim();
  void router.replace({
    name: 'CatalogModelsHome',
    query: queryValues({
      brand: selectedBrand,
      q: term,
      status: state,
      page: term === appliedSearch.value ? current : 1,
      page_size: size,
    }),
  });
}

function changeBrand(value: unknown) {
  if (typeof value === 'string') {
    navigate(search.value, status.value, 1, pageSize.value, value);
  }
}

function changeStatus(value: unknown) {
  navigate(search.value, paramText(value));
}

function resetSearch() {
  search.value = '';
  navigate('', '', 1, pageSize.value, '');
}

function onImported(brandId?: string) {
  const target = brands.value?.find((item) => item.id === brandId);
  const next = allBrands.value ? '' : (target?.code ?? '');
  search.value = '';
  scheduleSearch.cancel();
  if (
    next === brandKey.value &&
    !appliedSearch.value &&
    !status.value &&
    page.value === 1
  ) {
    reload();
  } else {
    navigate('', '', 1, pageSize.value, next);
  }
}

function onModelSaved(brandId: string, createdModelId?: string) {
  if (allBrands.value || brandId === brand.value?.id) reload();
  else workspace.chooseBrand(brandId);
  if (createdModelId && route.name === 'CatalogModelsHome') {
    const opener = document.activeElement;
    modelDetails.value?.open(
      brandId,
      createdModelId,
      opener instanceof HTMLElement && opener !== document.body
        ? opener
        : undefined,
    );
  }
}

function openDetails(brandId: string, modelId: string, event: MouseEvent) {
  const opener =
    event.currentTarget instanceof HTMLElement
      ? event.currentTarget
      : undefined;
  modelDetails.value?.open(brandId, modelId, opener);
}

function canCopyModel(model: CatalogModel) {
  return (
    canCopy.value &&
    writableBrands.value.has(model.brand_id) &&
    (!model.product_template_id || allows('template.bind')) &&
    (!model.variant_count || allows('variant.create'))
  );
}

function askToCopy(model: CatalogModel, event: MouseEvent) {
  if (!canCopyModel(model) || copySource.value) return;
  copySource.value = {
    model,
    opener:
      event.currentTarget instanceof HTMLElement
        ? event.currentTarget
        : undefined,
  };
  copyModalApi.open();
}

async function confirmCopy() {
  const source = copySource.value?.model;
  if (!source) return;
  const { brand_id: brandId, id } = source;
  await copyEditor.persist(
    () =>
      catalogApi.copyModel(
        brandId,
        id,
        copyEditor.idempotencyKey({ brandId, id }),
      ),
    (saved) => {
      copiedModel = saved;
      reload();
      void copyModalApi.close();
    },
  );
}

function askToDelete(model: CatalogModel) {
  if (deleting.value) return;
  deleteError.value = '';
  deleteTarget.value = model;
}

function refreshDeletedModel(id: string) {
  const current = data.value;
  if (current?.items.some((model) => model.id === id)) {
    const total = Math.max(0, current.total - 1);
    data.value = {
      ...current,
      items: current.items.filter((model) => model.id !== id),
      total,
    };
    const lastPage = Math.max(1, Math.ceil(total / pageSize.value));
    if (page.value > lastPage) {
      navigate(appliedSearch.value, status.value, lastPage);
      return;
    }
  }
  reload();
}

async function confirmDelete() {
  const model = deleteTarget.value;
  const account = accountId.value;
  if (!model || !account || !canDelete.value || deleting.value) return;
  deleting.value = true;
  deleteError.value = '';
  try {
    await catalogApi.deleteModel(model.brand_id, model.id, model.version);
    if (accountId.value !== account) return;
    deleteTarget.value = undefined;
    refreshDeletedModel(model.id);
    message.success($t('catalog.modelDeleted'));
  } catch (reason) {
    if (accountId.value !== account) return;
    switch (getHttpStatus(reason)) {
      case 404: {
        deleteTarget.value = undefined;
        refreshDeletedModel(model.id);
        break;
      }
      case 412: {
        deleteTarget.value = undefined;
        message.warning($t('catalog.stale'));
        reload();
        break;
      }
      default: {
        deleteError.value = getApiMessage(
          reason,
          $t('catalog.deleteModelFailed'),
        );
      }
    }
  } finally {
    deleting.value = false;
  }
}
</script>

<template>
  <CatalogPage
    allow-all-brands
    :brand-error="brandError"
    :brand-loading="brandLoading"
    :description="$t('catalog.modelDescription')"
    :title="$t('catalog.models')"
    @retry="workspace.reloadBrands"
  >
    <template #actions>
      <Button aria-haspopup="dialog" @click="bulkExchange?.open()">
        <template #icon><Download aria-hidden="true" class="size-4" /></template>
        {{ $t('bulk-exchange.title') }}
      </Button>
      <Button v-if="canImport" @click="modelQuickImport?.open()">{{
        $t('model-quick-import.title')
      }}</Button>
      <Button v-if="canImport" @click="modelImport?.open()">
        <template #icon><Upload aria-hidden="true" class="size-4" /></template>
        {{ $t('model-import.title') }}
      </Button>
      <Button v-if="canCreate" type="primary" @click="editor?.open()">
        <template #icon><Plus class="size-4" /></template>
        {{ $t('catalog.addModel') }}
      </Button>
    </template>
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
        <Select
          class="w-36"
          :aria-label="$t('catalog.brand')"
          :options="brandOptions"
          :placeholder="$t('catalog.brand')"
          :value="allBrands ? '' : brand?.code"
          option-filter-prop="label"
          show-search
          @change="changeBrand"
        />
        <Input
          v-model:value="search"
          :aria-label="$t('catalog.modelSearch')"
          class="!w-64"
          :maxlength="120"
          :placeholder="$t('catalog.modelSearch')"
          allow-clear
          @press-enter.prevent="applySearch"
          @update:value="() => scheduleSearch()"
        >
          <template #prefix
            ><Search class="size-4 text-muted-foreground"
          /></template>
        </Input>
        <Select
          :aria-label="$t('catalog.modelStatus')"
          class="w-32"
          :options="states"
          :placeholder="$t('catalog.modelStatus')"
          :value="status || undefined"
          allow-clear
          @change="changeStatus"
        />
        <Button html-type="submit"
          ><template #icon
            ><Search aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.filter') }}</Button
        >
        <Button @click="resetSearch"
          ><template #icon
            ><Eraser aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.clear') }}</Button
        >
      </form>
      <Alert
        v-if="missingBrand"
        class="mx-3 mb-3"
        :message="$t('catalog.brandMissing')"
        show-icon
        type="warning"
      />
      <Skeleton
        v-else-if="loading && !data"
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
        :scroll="{ x: 1060 }"
        row-key="id"
      >
        <template #emptyText>
          <Empty
            :description="
              $t(
                appliedSearch || status || !allBrands
                  ? 'catalog.noMatch'
                  : 'catalog.noItems',
              )
            "
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
          />
        </template>
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'factory_model'">
            {{ record.factory_model || '—' }}
          </template>
          <template v-else-if="column.key === 'colors'">
            {{ record.color_names?.join('、') || '—' }}
          </template>
          <template v-else-if="column.key === 'updated_at'">{{
            displayTime(record.updated_at)
          }}</template>
          <template v-else-if="column.key === 'updated_by'">{{
            record.updated_by_name ?? '—'
          }}</template>
          <template v-else-if="column.key === 'action'">
            <div
              class="flex flex-wrap items-center justify-center gap-x-3 gap-y-1"
            >
              <Button
                aria-haspopup="dialog"
                class="!px-0"
                type="link"
                size="small"
                @click="openDetails(record.brand_id, record.id, $event)"
              >
                <template #icon>
                  <component
                    :is="canEdit ? SquarePen : Eye"
                    aria-hidden="true"
                    class="size-4"
                  />
                </template>
                {{
                  $t(
                    canEdit ? 'catalog.editModelAction' : 'catalog.modelDetail',
                  )
                }}
              </Button>
              <Button
                v-if="canCopy"
                aria-haspopup="dialog"
                class="!px-0"
                type="link"
                size="small"
                :disabled="
                  !canCopyModel(record as CatalogModel) ||
                  copyEditor.saving.value
                "
                @click="askToCopy(record as CatalogModel, $event)"
              >
                <template #icon
                  ><Copy aria-hidden="true" class="size-4"
                /></template>
                {{ $t('catalog.copyModel') }}
              </Button>
              <Button
                aria-haspopup="dialog"
                class="!px-0"
                type="link"
                size="small"
                :disabled="loading || deleting || targets.has(record.id)"
                danger
                @click="askToDelete(record as CatalogModel)"
              >
                <template #icon>
                  <Trash2 aria-hidden="true" class="size-4" />
                </template>
                {{ $t(targets.has(record.id) ? 'management-requests.pending' : 'catalog.deleteModel') }}
              </Button>
            </div>
          </template>
        </template>
      </Table>
      <CatalogPagination
        v-if="data"
        :current="page"
        :page-size="pageSize"
        :total="data.total"
        @change="(current, size) => navigate(search, status, current, size)"
      />
    </div>
    <BulkExchangeDialog
      ref="bulkExchange"
      :brand-id="brand?.id"
      :brand-options="workspace.brandOptions.value"
      :can-import="allows('model.import') || allows('batch.import')"
      @imported="reload"
    />
    <IdentityEditor
      v-if="canCreate"
      :key="brand?.id"
      ref="editor"
      :brand="brand"
      :model-creation-brand-options="modelCreationBrandOptions"
      @saved="onModelSaved"
    />
    <ModelQuickImportDialog
      v-if="canImport"
      ref="modelQuickImport"
      @imported="onImported"
    />
    <ModelImportDialog
      v-if="canImport"
      ref="modelImport"
      :brand-options="
        modelCreationBrandOptions.filter((option) => !option.disabled)
      "
      @imported="onImported"
    />
    <ModelDetailsDrawer ref="modelDetails" @change="reload" />
    <CopyModal
      class="w-[min(400px,calc(100vw_-_20px))]"
      centered
      content-class="min-h-0 px-5"
      :fullscreen-button="false"
      :submitting="copyEditor.saving.value"
      :confirm-disabled="copyEditor.stale.value"
      :confirm-text="$t('catalog.copyModelConfirm')"
      :title="$t('catalog.copyModelTitle')"
    >
      <p
        v-if="copySource"
        class="text-center text-sm leading-relaxed wrap-anywhere"
      >
        {{
          $t('catalog.copyModelPrompt', { model: copySource.model.brand_model })
        }}
      </p>
      <Alert
        v-if="copyEditor.error.value"
        class="mt-3"
        :message="copyEditor.error.value"
        show-icon
        type="error"
      />
      <template #confirmIcon
        ><Copy aria-hidden="true" class="size-4"
      /></template>
    </CopyModal>
    <Modal
      :open="Boolean(deleteTarget && canDelete)"
      :cancel-button-props="{
        disabled: deleting,
        icon: h(X, { class: 'size-4' }),
      }"
      :cancel-text="$t('catalog.cancel')"
      :closable="!deleting"
      :confirm-loading="deleting"
      :keyboard="!deleting"
      :mask-closable="!deleting"
      :ok-button-props="{ danger: true, icon: h(Trash2, { class: 'size-4' }) }"
      :ok-text="$t('catalog.deleteModel')"
      :title="$t('catalog.deleteModelTitle')"
      width="min(400px, calc(100vw - 2rem))"
      centered
      @cancel="!deleting && (deleteTarget = undefined)"
      @ok="confirmDelete"
    >
      <p v-if="deleteTarget" class="m-0 break-words">
        {{
          $t('catalog.deleteModelConfirm', { model: deleteTarget.brand_model })
        }}
      </p>
      <p class="mb-0 mt-2 text-sm text-muted-foreground">
        {{ $t('catalog.deleteModelHelp') }}
      </p>
      <Alert
        v-if="deleteError"
        class="mt-3"
        :message="deleteError"
        show-icon
        type="error"
      />
    </Modal>
    <RequestDialog v-if="deleteTarget && !canDelete" fixed :brand-options="[]" :request-types="['formal_delete']"
      :preset="{ request_type: 'formal_delete', brand_id: deleteTarget.brand_id,
        target_id: deleteTarget.id, target_kind: 'model', target_version: deleteTarget.version,
        target_label: deleteTarget.brand_model, proposed_description: $t('catalog.deleteModel'), reason: '' }"
      @created="deleteTarget = undefined; refreshPending(); message.success($t('management-requests.sent'))"
      @close="deleteTarget = undefined" />
  </CatalogPage>
</template>
