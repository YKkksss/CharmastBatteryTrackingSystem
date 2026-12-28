<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type {
  ModelQr,
  ModelQrExportFormat,
  ModelQrOutputSize,
} from '#/api/core/model-qr';

import { computed, ref, useTemplateRef, watch } from 'vue';

import { Eye, Plus, RotateCw, SquarePen, Trash2 } from '@vben/icons';

import { Alert, Button, Form, FormItem, Input, Modal, Popconfirm, Table, Tag } from 'ant-design-vue';
import QrCreationFields from './qr-creation-fields.vue';
import QrNameCell from './qr-name-cell.vue';

import { modelQrApi } from '#/api/core/model-qr';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import CatalogPagination from './catalog-pagination.vue';
import { displayTime, useCatalogLoad } from './catalog-state';
import ModelQrCancelReview from './model-qr-cancel-review.vue';
import ModelQrBatchCreateDialog from './model-qr-batch-create-dialog.vue';
import ModelQrEditor from './model-qr-editor.vue';
import ModelQrExportModal from './model-qr-export-modal.vue';
import ModelQrPreview from './model-qr-preview.vue';
import ModelQrWithdrawal from './model-qr-withdrawal.vue';
import { useModelQrExport } from './use-model-qr-export';

const props = defineProps<{
  brandCode: string;
  brandId: string;
  brandName: string;
  canEdit: boolean;
  modelId: string;
  modelName: string;
}>();

const { administrator: isAdmin, allows } = useStaffPermissions();
const canCreate = computed(() => props.canEdit && allows('model.qr.create'));
const canEditPage = computed(() => props.canEdit && allows('model.qr.edit'));
const canSubmit = computed(() => props.canEdit && allows('model.qr.submit'));
const canOpenEditor = computed(
  () =>
    canEditPage.value || canSubmit.value || (props.canEdit && isAdmin.value),
);
const editor = useTemplateRef('editor');
const preview = useTemplateRef('preview');
const page = ref(1);
const pageSize = ref(10);
const listKey = computed(
  () => [props.brandId, props.modelId, page.value, pageSize.value] as const,
);
const {
  data,
  error: listError,
  loading,
  reload,
} = useCatalogLoad(listKey, ([brand, model, current, size], signal) =>
  modelQrApi.list(brand, model, current, size, signal),
);
const { error, idempotencyKey, persist, reset, saving } = useCatalogEditor();
const canExport = computed(() => allows('qr.export.bulk'));
const { clearSelection, rowSelection } = usePageRowSelection(
  () => data.value?.items,
);
const { exportSelected, exporting, exportError, exportRunId } =
  useModelQrExport();
const selectedIds = computed(() =>
  (rowSelection.value.selectedRowKeys ?? []).map(String),
);
const columns = computed<TableColumnsType<ModelQr>>(() => [
  { title: $t('model-qr.qr'), key: 'qr', width: 82 },
  { title: $t('model-qr.name'), key: 'name', width: 140 },
  { title: $t('model-qr.address'), key: 'url' },
  { title: $t('model-qr.requestedQuantity'), key: 'requested_quantity', width: 105 },
  { title: $t('model-qr.poNumber'), key: 'po_number', width: 127 },
  { title: $t('model-qr.snCode'), key: 'sn_code', width: 137 },
  { title: $t('model-qr.pageStatus'), key: 'status', width: 112 },
  { title: $t('model-qr.createdAt'), key: 'created_at', width: 160 },
  { title: $t('model-qr.createdBy'), key: 'created_by', width: 130 },
  { title: $t('model-qr.qrActions'), key: 'qrActions', width: 144 },
  { title: $t('model-qr.pageActions'), key: 'action', width: 194 },
]);
const colors: Record<ModelQr['status'], string> = {
  draft: 'default',
  failed: 'red',
  published: 'green',
  publishing: 'blue',
};
const publishing = computed(() =>
  data.value?.items.some((item) => item.status === 'publishing'),
);
watch([publishing, loading], ([pending, busy], _previous, onCleanup) => {
  if (pending && !busy && !listError.value) {
    const timer = setTimeout(reload, 2000);
    onCleanup(() => clearTimeout(timer));
  }
});

const formFields = useTemplateRef('formFields');
const creating = ref(false);
const batchCreating = useTemplateRef('batchCreating');
async function newQr() {
  const input = formFields.value?.input;
  if (!canCreate.value || saving.value || !input) return;
  await persist(
    () => modelQrApi.create(props.brandId, props.modelId, idempotencyKey(input), input),
    (qr) => {
      creating.value = false;
      reset();
      openPreview(qr);
      if (page.value === 1) reload();
      else page.value = 1;
    },
  );
}

function openPreview(qr: ModelQr) {
  preview.value?.open(props.brandId, props.modelId, qr);
}

async function exportRows(formats: ModelQrExportFormat[], size: ModelQrOutputSize) {
  if (!canExport.value) return;
  if (await exportSelected(selectedIds.value, formats, size)) {
    clearSelection();
    reload();
  }
}

function canDelete(qr: ModelQr) {
  return props.canEdit && isAdmin.value && !qr.withdrawal_required && !qr.withdrawal_can_request;
}

function deletionDisabled(qr: ModelQr) {
  return saving.value || qr.status === 'publishing' || qr.review_status === 'pending';
}

async function removeRow(qr: ModelQr) {
  if (!canDelete(qr) || deletionDisabled(qr)) return;
  await persist(
    () => modelQrApi.remove(props.brandId, props.modelId, qr),
    () => {
      if (data.value?.items.length === 1 && page.value > 1) page.value--;
      else reload();
    },
  );
}

function refresh() {
  reset();
  reload();
}

function editPage(qr: ModelQr) {
  editor.value?.open({
    brandCode: props.brandCode,
    brandId: props.brandId,
    brandName: props.brandName,
    modelId: props.modelId,
    modelName: props.modelName,
    qr,
  });
}

function refreshAfterRemoval() {
  if (data.value?.items.length === 1 && page.value > 1) page.value--;
  else reload();
}

function paginate(current: number, size: number) {
  page.value = current;
  pageSize.value = size;
}
</script>

<template>
  <section class="overflow-hidden rounded-lg border border-border bg-card">
    <header class="flex flex-wrap justify-end gap-2 p-3">
      <Button
        v-if="canExport && exportRunId"
        :href="
          $router.resolve({
            name: 'CatalogQrExport',
            params: { jobId: exportRunId },
            query: { brand: brandCode, from: 'models' },
          }).href
        "
        rel="noopener"
        target="_blank"
      >
        {{ $t('qr.viewRun') }}
      </Button>
      <ModelQrExportModal
        v-if="canExport && selectedIds.length"
        :count="selectedIds.length"
        :loading="exporting"
        @confirm="exportRows"
      />
      <Button :disabled="loading" @click="refresh">
        <template #icon><RotateCw class="size-4" /></template>
        {{ $t('catalog.reload') }}
      </Button>
      <Button v-if="canCreate" type="primary" :loading="saving" @click="reset(); creating = true">
        <template #icon><Plus class="size-4" /></template>
        {{ $t('model-qr.create') }}
      </Button>
      <Button
        v-if="canCreate"
        class="!border-emerald-600 !bg-emerald-600 !text-white hover:!border-emerald-500 hover:!bg-emerald-500"
        @click="batchCreating?.open()"
      >
        <template #icon><Plus class="size-4" /></template>
        {{ $t('model-qr.bulkCreate') }}
      </Button>
    </header>
    <Alert
      v-if="listError || error || exportError"
      class="m-3"
      :message="listError || error || exportError"
      type="error"
      show-icon
    />
    <Table
      :columns="columns"
      :data-source="data?.items"
      :loading="loading"
      :pagination="false"
      :row-selection="canExport ? rowSelection : undefined"
      :scroll="{ x: 1460 }"
      row-key="id"
      size="middle"
      table-layout="fixed"
    >
      <template #bodyCell="{ column, record }">
        <span v-if="column.key === 'name'" class="break-all font-medium">{{ record.qr_name }}</span>
        <button
          v-else-if="column.key === 'qr'"
          type="button"
          class="inline-flex rounded-sm"
          :aria-label="$t('model-qr.preview')"
          @click="openPreview(record as ModelQr)"
        >
          <img
            :src="modelQrApi.thumbnail(brandId, modelId, record.id)"
            :alt="$t('qr.previewAlt')"
            width="54"
            height="54"
            loading="lazy"
          />
        </button>
        <code v-else-if="column.key === 'url'" class="break-all text-xs">{{
          record.url
        }}</code>
        <span v-else-if="column.key === 'requested_quantity'" class="tabular-nums">
          {{ record.requested_quantity ?? '—' }}
        </span>
        <span
          v-else-if="column.key === 'po_number' || column.key === 'sn_code'"
          class="break-all"
        >{{ record[column.key] || '—' }}</span>
        <Tag
          v-else-if="column.key === 'status'"
          :color="colors[record.status as ModelQr['status']]"
        >
          {{
            $t(
              record.withdrawal_review_status === 'pending'
                ? 'model-qr.withdrawalPending'
                : record.withdrawal_job_status === 'failed'
                  ? 'model-qr.withdrawalFailed'
                  : ['queued', 'running'].includes(record.withdrawal_job_status)
                    ? 'model-qr.withdrawing'
                    : record.review_status === 'pending'
                      ? 'model-qr.pendingReview'
                      : record.review_status === 'returned'
                        ? 'model-qr.returned'
                        : record.status === 'published' &&
                            record.unpublished_changes
                          ? 'model-qr.hasChanges'
                          : `model-qr.status.${record.status}`,
            )
          }}
        </Tag>
        <time
          v-else-if="column.key === 'created_at'"
          :datetime="record.created_at"
        >
          {{ displayTime(record.created_at) }}
        </time>
        <span v-else-if="column.key === 'created_by'" class="break-all">
          {{ record.created_by_name || '—' }}
        </span>
        <div
          v-else-if="column.key === 'qrActions'"
          class="flex flex-wrap items-center justify-center gap-2"
        >
          <QrNameCell
            v-if="canEditPage"
            :qr="record as ModelQr"
            :model-name="modelName"
            :editable="canEditPage"
            button-only
            @saved="reload"
          />
          <Popconfirm
            v-if="canDelete(record as ModelQr)"
            :title="$t('model-qr.deleteConfirm')"
            :disabled="deletionDisabled(record as ModelQr)"
            @confirm="removeRow(record as ModelQr)"
          >
            <Button
              type="link"
              size="small"
              class="!p-0"
              :disabled="deletionDisabled(record as ModelQr)"
              danger
            >
              <template #icon><Trash2 class="size-4" /></template>
              {{ $t('catalog.deleteModel') }}
            </Button>
          </Popconfirm>
          <span v-if="!canEditPage && !canDelete(record as ModelQr)">—</span>
        </div>
        <div
          v-else-if="column.key === 'action'"
          class="flex flex-wrap items-center justify-center gap-2"
        >
          <Button
            type="link"
            size="small"
            class="!p-0"
            @click="openPreview(record as ModelQr)"
          >
            <template #icon><Eye class="size-4" /></template>
            {{ $t('model-qr.preview') }}
          </Button>
          <Button
            v-if="canOpenEditor"
            type="link"
            size="small"
            class="!p-0"
            @click="editPage(record as ModelQr)"
          >
            <template #icon><SquarePen class="size-4" /></template>
            {{ $t('model-qr.edit') }}
          </Button>
          <ModelQrCancelReview
            v-if="record.review_status === 'pending' && canSubmit"
            :qr="record as ModelQr"
            :disabled="saving"
            compact
            @cancelled="reload"
            @refresh="reload"
          />
          <ModelQrWithdrawal
            v-else-if="record.withdrawal_can_request"
            :brand-id="brandId"
            :model-id="modelId"
            :qr="record as ModelQr"
            :disabled="saving"
            compact
            @requested="reload"
            @refresh="reload"
          />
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
  </section>

  <Modal v-model:open="creating" centered :width="560" :confirm-loading="saving"
    :z-index="1080" :body-style="{ maxHeight: 'calc(100dvh - 175px)', overflowY: 'auto' }"
    :closable="!saving" :mask-closable="!saving" :keyboard="!saving" :cancel-button-props="{ disabled: saving }"
    :ok-button-props="{ disabled: !formFields?.input }" :ok-text="$t('model-qr.generate')"
    :title="$t('model-qr.create')" @ok="newQr">
    <Form v-if="creating" layout="vertical" class="px-1 pt-3">
      <Alert v-if="error" class="mb-4" show-icon type="error" :message="error" />
      <FormItem :label="$t('catalog.brandModel')">
        <Input :value="modelName" readonly />
      </FormItem>
      <QrCreationFields ref="formFields" :brand="brandId" :model="modelId" :disabled="saving" />
    </Form>
  </Modal>
  <ModelQrPreview ref="preview" />
  <ModelQrBatchCreateDialog
    ref="batchCreating"
    :brand-id="brandId"
    :model-id="modelId"
    @created="reload"
  />
  <ModelQrEditor
    ref="editor"
    :items="data?.items"
    @saved="reload"
    @removed="refreshAfterRemoval"
  />
</template>
