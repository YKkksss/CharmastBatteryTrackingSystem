<script lang="ts" setup>
import type { TableColumnsType, TableProps } from 'ant-design-vue';

import type { BatchLink, QrDelivery, QrPurpose } from '#/api/core/qr';

import { computed, onDeactivated, ref, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useVbenModal } from '@vben/common-ui';
import { Copy, Download, Eraser, RotateCw, Search } from '@vben/icons';
import { useClipboard, useEventListener } from '@vueuse/core';
import {
  Alert,
  Button,
  Empty,
  Image,
  Input,
  message,
  Select,
  Table,
  Tag,
} from 'ant-design-vue';

import {
  canPreprintLink,
  maxQrBatches,
  preprintOptions,
  qrApi,
} from '#/api/core/qr';
import { getApiMessage } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import CatalogPicker from './catalog-picker.vue';
import { modelOptions, variantOptions } from './catalog-choices';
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
const workspace = useCatalogBrand('CatalogLinks', { allowAllBrands: true });
const { brand, brandError, brandLoading, brands } = workspace;
const clipboard = useClipboard({ legacy: true });
const { administrator, allows } = useStaffPermissions();

const search = ref('');
const status = computed(() => paramText(route.query.state));
const verification = computed(() => paramText(route.query.verification));
const term = computed(() => paramText(route.query.q).slice(0, 120));
const model = computed(() => paramText(route.query.model));
const variant = computed(() => paramText(route.query.variant));
const brandKey = computed(() => paramText(route.query.brand));
const page = computed(() => pageIn(route.query.page));
const pageSize = computed(() => pageSizeIn(route.query.page_size));
const selections = shallowRef(new Map<string, BatchLink>());
const selectedRows = computed(() => [...selections.value.values()]);
const canExportSelection = computed(
  () =>
    selectedRows.value.length > 0 && selectedRows.value.every(canExportLink),
);
const canPreprintSelection = computed(
  () =>
    selectedRows.value.some((row) => !canExportLink(row)) &&
    selectedRows.value.every(canPreprintLink),
);
const exportRows = shallowRef<BatchLink[]>([]);
const delivery = ref<QrDelivery>('package');
const exportPurpose = ref<QrPurpose>('publication');
const saving = ref(false);
const exportError = ref('');
const previewImage = ref('');
const previewOpen = ref(false);
let requestKey = '';

useEventListener('keydown', ({ key }) => {
  if (key === 'Escape') previewOpen.value = false;
});
onDeactivated(() => (previewOpen.value = false));

const stateOptions = ['unassigned', 'reserved', 'serving', 'tombstone'].map(
  (value) => ({
    get label() {
      return $t('qr.state.' + value);
    },
    value,
  }),
);
const verificationOptions = ['passed', 'not_checked'].map((value) => ({
  get label() {
    return $t('qr.check.' + value);
  },
  value,
}));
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
const key = computed(() => {
  if (brandLoading.value || brandError.value || missingBrand.value)
    return undefined;
  return [
    brand.value?.id,
    model.value,
    variant.value,
    term.value,
    status.value,
    verification.value,
    page.value,
    pageSize.value,
  ] as const;
});
const { data, error, loading, reload } = useCatalogLoad(
  key,
  (
    [brandId, modelId, variantId, q, state, verificationStatus, current, size],
    signal,
  ) =>
    qrApi.links(
      {
        brand_id: brandId,
        include_preview: true,
        model_id: modelId || undefined,
        variant_id: variantId || undefined,
        q: q || undefined,
        state: state || undefined,
        verification_status: verificationStatus || undefined,
        page: current,
        page_size: size,
      },
      signal,
    ),
);
const columns = computed<TableColumnsType<BatchLink>>(() => [
  { title: $t('catalog.brand'), dataIndex: 'brand_name', width: 98 },
  { title: $t('qr.modelColor'), key: 'identity', width: 140 },
  { title: $t('catalog.batchCode'), key: 'batch', width: 128 },
  { title: $t('qr.batchQr'), key: 'preview', width: 88 },
  { title: $t('qr.targetUrl'), key: 'url', width: 235 },
  { title: $t('qr.readiness'), key: 'readiness', width: 136 },
  { title: $t('qr.verifiedAt'), key: 'verified', width: 128 },
  { title: $t('catalog.operations'), key: 'actions', width: 192 },
]);
const rowSelection = computed<TableProps<BatchLink>['rowSelection']>(() => ({
  selectedRowKeys: [...selections.value.keys()],
  preserveSelectedRowKeys: true,
  getCheckboxProps: (row) => ({ disabled: !canSelectLink(row) }),
  onChange(keys, rows) {
    if (keys.length > maxQrBatches) {
      message.warning($t('qr.selectionLimit', { count: maxQrBatches }));
      return;
    }
    const available = new Map([
      ...selections.value,
      ...rows.filter(Boolean).map((row) => [row.batch_id, row] as const),
    ]);
    selections.value = new Map(
      keys.flatMap((id) => {
        const row = available.get(String(id));
        return row && canSelectLink(row) ? [[row.batch_id, row] as const] : [];
      }),
    );
  },
}));

const [ConfirmModal, confirmModalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onClosed() {
    exportRows.value = [];
    exportError.value = '';
    requestKey = '';
  },
  onConfirm: submitExport,
});

watch(term, (q) => (search.value = q), { immediate: true });
const { apply: applySearch, schedule: scheduleSearch } = useTableSearch(() => {
  if (route.name === 'CatalogLinksHome') navigate({});
});
watch(
  () => route.name,
  (name, previous) => {
    if (name === 'CatalogLinksHome' && previous === 'CatalogQrExport') reload();
  },
);
watch(
  [brandKey, model, variant, term, status, verification],
  () => (selections.value = new Map()),
);
watch(data, (result) => {
  const next = new Map(selections.value);
  for (const row of result?.items ?? []) {
    if (next.has(row.batch_id)) {
      if (!canSelectLink(row)) next.delete(row.batch_id);
      else next.set(row.batch_id, row);
    }
  }
  selections.value = next;
});

function navigate(changes: Record<string, number | string | undefined>) {
  scheduleSearch.cancel();
  const q = search.value.trim();
  void router.replace({
    name: 'CatalogLinksHome',
    query: queryValues({
      brand: brandKey.value,
      model: model.value,
      variant: variant.value,
      q,
      state: status.value,
      verification: verification.value,
      page_size: pageSize.value,
      ...changes,
      page: q !== term.value ? 1 : changes.page,
    }),
  });
}

function reset() {
  search.value = '';
  navigate({ brand: '', model: '', variant: '', state: '', verification: '' });
}

function loadModels(q: string, signal: AbortSignal) {
  return brand.value
    ? modelOptions(brand.value.id, q, signal)
    : Promise.resolve([]);
}

function loadVariants(q: string, signal: AbortSignal) {
  return brand.value && model.value
    ? variantOptions(brand.value.id, model.value, q, signal)
    : Promise.resolve([]);
}

async function copyLink(target: string | null) {
  if (!target) return;
  try {
    await clipboard.copy(target);
    if (clipboard.copied.value) message.success($t('catalog.routeCopied'));
    else message.error($t('catalog.routeCopyFailed'));
  } catch {
    message.error($t('catalog.routeCopyFailed'));
  }
}

function canExportLink(row: BatchLink) {
  return (
    row.blocked_reason === null &&
    (administrator.value || (row.state === 'serving' && Boolean(row.issued_at)))
  );
}

function canSelectLink(row: BatchLink) {
  return (
    (allows('qr.export.bulk') && canExportLink(row)) ||
    (administrator.value && canPreprintLink(row))
  );
}

function showPreview(source: string) {
  previewImage.value = source;
  previewOpen.value = true;
}

function openExport(
  mode: QrDelivery,
  rows: BatchLink[],
  purpose: QrPurpose = 'publication',
) {
  if (
    purpose === 'preprint'
      ? !administrator.value
      : !allows(mode === 'single' ? 'qr.export.single' : 'qr.export.bulk')
  )
    return;
  const eligible = purpose === 'preprint' ? canPreprintLink : canExportLink;
  if (!rows.length || !rows.every(eligible)) return;
  delivery.value = mode;
  exportPurpose.value = purpose;
  exportRows.value = rows;
  requestKey = crypto.randomUUID();
  exportError.value = '';
  confirmModalApi.open();
}

async function submitExport() {
  if (saving.value) return;
  saving.value = true;
  exportError.value = '';
  try {
    const result = await qrApi.create(
      exportRows.value.map((row) => row.batch_id),
      delivery.value,
      requestKey,
      exportPurpose.value === 'preprint'
        ? preprintOptions(exportRows.value)
        : undefined,
    );
    saving.value = false;
    await confirmModalApi.close();
    await router.push({
      name: 'CatalogQrExport',
      params: { jobId: result.resource_id },
      query: route.query,
    });
  } catch (reason) {
    exportError.value = getApiMessage(reason, $t('qr.exportFailed'));
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <CatalogPage
    allow-all-brands
    :brand-error="brandError"
    :brand-loading="brandLoading"
    :title="$t('qr.title')"
    :description="$t('qr.description')"
    @retry="workspace.reloadBrands"
  >
    <template #actions>
      <Button
        v-if="administrator"
        :disabled="!canPreprintSelection"
        @click="openExport('package', selectedRows, 'preprint')"
      >
        <template #icon><Download class="size-4" /></template>
        {{ $t('qr.preprint.exportPackage') }}
      </Button>
      <Button
        v-if="allows('qr.export.bulk')"
        type="primary"
        :disabled="!canExportSelection"
        @click="openExport('package', selectedRows)"
      >
        <template #icon><Download class="size-4" /></template>
        {{ $t('qr.exportPackage') }}
      </Button>
    </template>
    <Alert
      v-if="data?.test_only"
      class="mb-4"
      :message="$t('qr.testOnly')"
      show-icon
      type="warning"
    />
    <section class="overflow-hidden rounded-lg border border-border bg-card">
      <form
        class="flex flex-wrap items-center gap-2 p-3"
        @submit.prevent="applySearch"
      >
        <Select
          class="!w-32"
          :aria-label="$t('catalog.brand')"
          :options="brandOptions"
          :value="brand?.code ?? brandKey"
          @change="
            (value) =>
              navigate({ brand: String(value ?? ''), model: '', variant: '' })
          "
        />
        <CatalogPicker
          class="!w-32"
          :label="$t('catalog.model')"
          :scope="brand?.id ?? ''"
          :disabled="!brand"
          :load="loadModels"
          :value="model || undefined"
          @update:value="(value) => navigate({ model: value, variant: '' })"
        />
        <CatalogPicker
          class="!w-28"
          :label="$t('catalog.color')"
          :scope="model"
          :disabled="!brand || !model"
          :load="loadVariants"
          :value="variant || undefined"
          @update:value="(value) => navigate({ variant: value })"
        />
        <Input
          v-model:value="search"
          class="!w-48"
          allow-clear
          :maxlength="120"
          :aria-label="$t('qr.search')"
          :placeholder="$t('qr.search')"
          @press-enter.prevent="applySearch"
          @update:value="() => scheduleSearch()"
        >
          <template #prefix
            ><Search class="size-4 text-muted-foreground"
          /></template>
        </Input>
        <Select
          class="!w-36"
          allow-clear
          :aria-label="$t('qr.routeState')"
          :placeholder="$t('qr.routeState')"
          :options="stateOptions"
          :value="status || undefined"
          @change="
            (value) =>
              navigate({ state: typeof value === 'string' ? value : undefined })
          "
        />
        <Select
          class="!w-32"
          allow-clear
          :aria-label="$t('qr.verification')"
          :placeholder="$t('qr.verification')"
          :options="verificationOptions"
          :value="verification || undefined"
          @change="
            (value) =>
              navigate({
                verification: typeof value === 'string' ? value : undefined,
              })
          "
        />
        <Button html-type="submit"
          ><template #icon
            ><Search aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.filter') }}</Button
        >
        <Button type="text" @click="reset"
          ><template #icon
            ><Eraser aria-hidden="true" class="size-4"
          /></template>
          {{ $t('qr.reset') }}
        </Button>
        <span v-if="selections.size" class="text-sm text-muted-foreground">{{
          $t('qr.selected', { count: selections.size })
        }}</span>
      </form>
      <Alert
        v-if="missingBrand || error"
        class="m-3"
        :message="error || $t('catalog.brandMissing')"
        show-icon
        type="error"
      >
        <template v-if="error" #action
          ><Button size="small" @click="reload"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          ></template
        >
      </Alert>
      <Table
        v-else
        class="catalog-table"
        :columns="columns"
        :data-source="data?.items ?? []"
        :loading="{ spinning: loading, delay: 200 }"
        :pagination="false"
        :row-selection="rowSelection"
        :scroll="{ x: 1190 }"
        row-key="batch_id"
        size="middle"
      >
        <template #emptyText
          ><Empty
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
            :description="$t('catalog.noItems')"
        /></template>
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'identity'">
            <div class="font-medium">{{ record.product_label }}</div>
            <div class="text-xs text-muted-foreground">
              {{ record.color_label }}
            </div>
          </template>
          <template v-else-if="column.key === 'batch'">
            <div class="font-medium">{{ record.batch_code }}</div>
            <div class="text-xs text-muted-foreground">
              {{ record.manufacture_month }}
            </div>
          </template>
          <template v-else-if="column.key === 'preview'">
            <button
              v-if="record.preview_png"
              type="button"
              class="mx-auto grid cursor-zoom-in place-items-center rounded-md border border-border bg-white p-0.5 transition-colors hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              :aria-label="$t('qr.previewBatch', { code: record.batch_code })"
              :title="$t('qr.previewBatch', { code: record.batch_code })"
              @click="showPreview(record.preview_png)"
            >
              <img
                :src="record.preview_png"
                alt=""
                class="block size-[57px]"
                width="57"
                height="57"
              />
            </button>
            <span v-else class="text-muted-foreground">—</span>
          </template>
          <template v-else-if="column.key === 'url'">
            <span
              class="line-clamp-2 break-all text-sm"
              :title="record.qr_url ?? undefined"
              >{{ record.qr_url ?? '—' }}</span
            >
          </template>
          <template v-else-if="column.key === 'readiness'">
            <div
              v-if="record.blocked_reason"
              class="flex flex-wrap justify-center gap-1"
            >
              <Tag class="m-0">{{
                $t('qr.block.' + record.blocked_reason)
              }}</Tag>
              <Tag
                v-if="
                  record.preprinted_at || canPreprintLink(record as BatchLink)
                "
                class="m-0"
                color="warning"
              >
                {{
                  $t(
                    record.preprinted_at
                      ? 'qr.preprint.preprinted'
                      : 'qr.preprint.eligible',
                  )
                }}
              </Tag>
            </div>
            <Tag
              v-else
              :color="
                record.verification_status === 'passed' ? 'success' : 'blue'
              "
              class="m-0"
            >
              {{
                $t(
                  record.verification_status === 'passed'
                    ? 'qr.issued'
                    : 'qr.ready',
                )
              }}
            </Tag>
          </template>
          <template v-else-if="column.key === 'verified'">
            {{ record.verified_at ? displayTime(record.verified_at) : '—' }}
          </template>
          <template v-else-if="column.key === 'actions'">
            <div class="flex flex-wrap justify-center whitespace-nowrap">
              <Button
                size="small"
                type="link"
                :disabled="!record.qr_url"
                @click="copyLink(record.qr_url)"
                ><template #icon
                  ><Copy aria-hidden="true" class="size-4" /></template
                >{{ $t('qr.copy') }}</Button
              >
              <Button
                v-if="allows('qr.export.single')"
                size="small"
                type="link"
                :disabled="
                  !canExportLink(record as BatchLink) &&
                  !(administrator && canPreprintLink(record as BatchLink))
                "
                @click="
                  openExport(
                    'single',
                    [record as BatchLink],
                    record.blocked_reason ? 'preprint' : 'publication',
                  )
                "
                ><template #icon
                  ><Download aria-hidden="true" class="size-4"
                /></template>
                {{
                  $t(
                    record.blocked_reason &&
                      canPreprintLink(record as BatchLink)
                      ? 'qr.preprint.single'
                      : 'qr.single',
                  )
                }}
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
        @change="
          (current, size) => navigate({ page: current, page_size: size })
        "
      />
    </section>
    <Image
      :src="previewImage || undefined"
      :alt="$t('qr.previewAlt')"
      :wrapper-style="{ display: 'none' }"
      :preview="{
        visible: previewOpen,
        onVisibleChange: (visible) => (previewOpen = visible),
      }"
    />
    <ConfirmModal
      class="w-[720px]"
      centered
      open-auto-focus
      :fullscreen-button="false"
      :submitting="saving"
      :confirm-text="
        $t(
          exportPurpose === 'preprint'
            ? 'qr.preprint.confirmButton'
            : 'qr.createExport',
        )
      "
      :title="
        $t(
          exportPurpose === 'preprint'
            ? delivery === 'single'
              ? 'qr.preprint.single'
              : 'qr.preprint.exportPackage'
            : delivery === 'single'
              ? 'qr.single'
              : 'qr.exportPackage',
        )
      "
    >
      <Alert
        v-if="exportError"
        class="mb-3"
        :message="exportError"
        show-icon
        type="error"
      />
      <Alert
        v-if="data?.test_only"
        class="mb-3"
        :message="$t('qr.testOnly')"
        show-icon
        type="warning"
      />
      <Alert
        v-if="exportPurpose === 'preprint'"
        class="mb-3"
        :message="$t('qr.preprint.confirmHint')"
        show-icon
        type="warning"
      />
      <p class="mb-3 text-sm text-muted-foreground">
        {{
          $t(
            exportPurpose === 'preprint'
              ? 'qr.preprint.selection'
              : 'qr.confirmCopy',
            { count: exportRows.length },
          )
        }}
      </p>
      <ul
        class="max-h-64 space-y-2 overflow-y-auto rounded-md border border-border p-3"
      >
        <li v-for="row in exportRows" :key="row.batch_id" class="text-sm">
          <span class="font-medium"
            >{{ row.brand_name }} · {{ row.product_label }} ·
            {{ row.color_label }} · {{ row.batch_code }}</span
          >
          <div class="break-all text-xs text-muted-foreground">
            {{
              exportPurpose === 'preprint'
                ? $t('qr.preprint.domain', { host: row.preprint_host })
                : row.qr_url
            }}
          </div>
        </li>
      </ul>
    </ConfirmModal>
  </CatalogPage>
</template>
