<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { ModelQr } from '#/api/core/model-qr';

import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue';

import { Download, Eye, Plus, RotateCw, SquarePen } from '@vben/icons';
import {
  Alert,
  Button,
  Input,
  Modal,
  Popconfirm,
  Table,
  Tag,
} from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { getApiMessage } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPagination from './catalog-pagination.vue';
import { useCatalogEditor } from './catalog-editor-state';
import { useCatalogLoad } from './catalog-state';
import ContentEditorDrawer from './content-editor-drawer.vue';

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
  () => canEditPage.value || canSubmit.value || (props.canEdit && isAdmin.value),
);
const reviewReason = ref('');
const editor = useTemplateRef('editor');
const editRecord = shallowRef<ModelQr>();
const previewId = ref<string>();
const previewRecord = shallowRef<ModelQr>();
const page = ref(1);
const pageSize = ref(10);
const selected = computed(
  () =>
    data.value?.items.find((item) => item.id === previewId.value) ??
    previewRecord.value,
);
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
const { error, idempotencyKey, persist, reset, saving } =
  useCatalogEditor();
const {
  error: editError,
  persist: persistEdit,
  reset: resetEdit,
  saving: editSaving,
  stale: editStale,
} = useCatalogEditor();
watch(data, (result) => {
  const item = result?.items.find(({ id }) => id === editRecord.value?.id);
  if (item) editRecord.value = item;
});
const reviewPending = computed(() => editRecord.value?.review_status === 'pending');
const editReadonly = computed(
  () => !canEditPage.value || reviewPending.value || editRecord.value?.status === 'publishing',
);
const preview = useCatalogLoad(previewId, async (id, signal) => {
  const [image, page] = await Promise.allSettled([
    modelQrApi.image(props.brandId, props.modelId, id, signal),
    modelQrApi.savedPreview(props.brandId, props.modelId, id, signal),
  ]);
  return {
    html: page.status === 'fulfilled' ? page.value.html : undefined,
    image: image.status === 'fulfilled' ? image.value.image_url : undefined,
    error:
      page.status === 'rejected' || image.status === 'rejected'
        ? getApiMessage(
            page.status === 'rejected'
              ? page.reason
              : (image as PromiseRejectedResult).reason,
            $t('content-editor.previewFailed'),
          )
        : undefined,
  };
});
const previewImage = computed(
  () => preview.data.value?.image ?? selected.value?.image_url,
);
const columns = computed<TableColumnsType<ModelQr>>(() => [
  { title: $t('model-qr.address'), key: 'url' },
  { title: $t('catalog.status'), key: 'status', width: 100 },
  { title: $t('catalog.operations'), key: 'action', width: 205 },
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

async function newQr() {
  if (!canCreate.value || saving.value) return;
  await persist(
    () => modelQrApi.create(props.brandId, props.modelId, idempotencyKey({})),
    (qr) => {
      reset();
      openPreview(qr);
      if (page.value === 1) reload();
      else page.value = 1;
    },
  );
}

function openPreview(qr: ModelQr) {
  previewRecord.value = qr;
  previewId.value = qr.id;
}

function closePreview() {
  previewId.value = undefined;
  previewRecord.value = undefined;
}

function refresh() {
  reset();
  reload();
}

function editPage(qr: ModelQr) {
  closePreview();
  resetEdit();
  reviewReason.value = '';
  editRecord.value = qr;
  editor.value?.open({
    brandCode: props.brandCode,
    brandId: props.brandId,
    brandName: props.brandName,
    id: qr.id,
    mode: 'qr',
    modelId: props.modelId,
    modelName: props.modelName,
  });
}

function updatedEditRecord(qr: ModelQr) {
  editRecord.value = qr;
  reload();
}

function refreshEditor() {
  resetEdit();
  reload();
  void editor.value?.reload();
}

function editActionDisabled(blocked: boolean, version: number) {
  const qr = editRecord.value;
  return (
    !qr ||
    blocked ||
    !version ||
    qr.version > version ||
    editSaving.value ||
    editStale.value ||
    qr.status === 'publishing'
  );
}

async function publish(version: number) {
  const qr = editRecord.value;
  if (!qr) return;
  await persistEdit(
    () => modelQrApi.publish(props.brandId, props.modelId, { ...qr, version }),
    updatedEditRecord,
  );
}

async function submit(version: number) {
  const qr = editRecord.value;
  if (!qr) return;
  await persistEdit(
    () => modelQrApi.submit(props.brandId, props.modelId, { ...qr, version }),
    updatedEditRecord,
  );
}

async function decide(version: number, decision: 'approve' | 'return') {
  const qr = editRecord.value;
  const reason = reviewReason.value.trim();
  if (!qr || (decision === 'return' && !reason)) return;
  await persistEdit(
    () => modelQrApi.decide(props.brandId, props.modelId, { ...qr, version }, decision, reason),
    (updated) => {
      reviewReason.value = '';
      updatedEditRecord(updated);
    },
  );
}

async function remove(version: number) {
  const qr = editRecord.value;
  if (!qr) return;
  await persistEdit(
    () => modelQrApi.remove(props.brandId, props.modelId, { ...qr, version }),
    () => {
      void editor.value?.close();
      editRecord.value = undefined;
      if (data.value?.items.length === 1 && page.value > 1) page.value--;
      else reload();
    },
  );
}

function paginate(current: number, size: number) {
  page.value = current;
  pageSize.value = size;
}
</script>

<template>
  <section class="overflow-hidden rounded-lg border border-border bg-card">
    <header class="flex justify-end gap-2 p-3">
      <Button :disabled="loading" @click="refresh">
        <template #icon><RotateCw class="size-4" /></template>
        {{ $t('catalog.reload') }}
      </Button>
      <Button v-if="canCreate" type="primary" :loading="saving" @click="newQr">
        <template #icon><Plus class="size-4" /></template>
        {{ $t('model-qr.create') }}
      </Button>
    </header>
    <Alert
      v-if="listError || (error && !previewId)"
      class="m-3"
      :message="listError || error"
      type="error"
      show-icon
    />
    <Table
      :columns="columns"
      :data-source="data?.items"
      :loading="loading"
      :pagination="false"
      :scroll="{ x: 690 }"
      row-key="id"
      size="middle"
      table-layout="fixed"
    >
      <template #bodyCell="{ column, record }">
        <code v-if="column.key === 'url'" class="break-all text-xs">{{
          record.url
        }}</code>
        <Tag
          v-else-if="column.key === 'status'"
          :color="colors[record.status as ModelQr['status']]"
        >
          {{
            $t(
              record.review_status === 'pending'
                ? 'model-qr.pendingReview'
                : record.review_status === 'returned'
                  ? 'model-qr.returned'
                  : record.status === 'published' && record.unpublished_changes
                    ? 'model-qr.hasChanges'
                    : 'model-qr.status.' + record.status,
            )
          }}
        </Tag>
        <div
          v-else-if="column.key === 'action'"
          class="flex flex-wrap items-center gap-2"
        >
          <Button
            type="link"
            size="small"
            class="!p-0"
            @click="openPreview(record as ModelQr)"
          >
            <template #icon><Eye class="size-4" /></template>
            {{ $t('content-editor.preview') }}
          </Button>
          <Button
            v-if="canOpenEditor"
            type="link"
            size="small"
            class="!p-0"
            @click="editPage(record as ModelQr)"
          >
            <template #icon><SquarePen class="size-4" /></template>
            {{ $t('content-editor.batchEdit') }}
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
  </section>

  <Modal
    :open="!!previewId"
    :title="$t('content-editor.preview')"
    :width="940"
    :z-index="1080"
    centered
    @cancel="closePreview"
  >
    <template v-if="selected">
      <div class="mb-3 flex items-center gap-3">
        <img
          v-if="previewImage"
          :src="previewImage"
          :alt="$t('qr.previewAlt')"
          width="72"
          height="72"
        />
        <div class="min-w-0">
          <code class="block break-all text-xs">{{ selected.url }}</code>
          <Button
            v-for="format in ['png', 'svg'] as const"
            :key="format"
            type="link"
            size="small"
            class="!p-0"
            :href="modelQrApi.download(brandId, modelId, selected.id, format)"
            :download="`qr-${selected.token}.${format}`"
          >
            <template #icon><Download class="size-4" /></template>
            {{ $t('model-qr.download', { format: format.toUpperCase() }) }}
          </Button>
          <Button
            v-if="selected.published_at"
            class="ml-3 !p-0"
            type="link"
            size="small"
            :href="selected.url"
            target="_blank"
            rel="noopener noreferrer"
          >
            {{ $t('model-qr.link') }}
          </Button>
        </div>
      </div>
      <Alert
        v-if="preview.error.value || preview.data.value?.error"
        class="mb-3"
        :message="preview.error.value || preview.data.value?.error"
        type="error"
        show-icon
      />
      <iframe
        v-if="preview.data.value?.html"
        class="h-[52vh] w-full rounded-md border border-border bg-white"
        sandbox=""
        :srcdoc="preview.data.value.html"
        :title="$t('content-editor.preview')"
      ></iframe>
    </template>
    <template #footer>
      <Button @click="closePreview">
        {{ $t('catalog.closeDetails') }}
      </Button>
    </template>
  </Modal>
  <ContentEditorDrawer
    ref="editor"
    :qr-busy="editSaving"
    :qr-readonly="editReadonly"
    :qr-review-pending="reviewPending"
    @saved="reload"
  >
    <template #qr-actions="{ version, blocked }">
      <template v-if="editRecord && canEdit">
        <Alert
          v-if="editError || editRecord.error"
          :message="editError || editRecord.error"
          type="error"
          show-icon
        />
        <Alert
          v-if="editRecord.review_status === 'returned' && editRecord.review_reason"
          :message="editRecord.review_reason"
          type="warning"
          show-icon
        />
        <Input.TextArea
          v-if="reviewPending && editRecord.can_decide && isAdmin"
          v-model:value="reviewReason"
          :aria-label="$t('model-qr.reviewReason')"
          :placeholder="$t('model-qr.reviewReason')"
          :maxlength="500"
          :rows="2"
        />
        <div class="flex flex-wrap items-center gap-2">
          <Popconfirm
            v-if="isAdmin && !reviewPending"
            :title="$t('model-qr.deleteConfirm')"
            :disabled="editActionDisabled(blocked, version)"
            @confirm="remove(version)"
          >
            <Button :disabled="editActionDisabled(blocked, version)" danger>
              {{ $t('catalog.deleteModel') }}
            </Button>
          </Popconfirm>
          <Popconfirm
            v-if="isAdmin && !editRecord.review_required"
            :title="$t('model-qr.publishConfirm')"
            :disabled="editActionDisabled(blocked, version)"
            @confirm="publish(version)"
          >
            <Button
              :disabled="editActionDisabled(blocked, version)"
              type="primary"
            >
              {{ $t('model-qr.publish') }}
            </Button>
          </Popconfirm>
          <Button
            v-if="editRecord.review_required && canSubmit && !reviewPending"
            :disabled="
              editActionDisabled(blocked, version) ||
              (!editRecord.unpublished_changes && version === editRecord.version)
            "
            type="primary"
            @click="submit(version)"
          >
            {{ $t('model-qr.submitReview') }}
          </Button>
          <template v-if="reviewPending && editRecord.can_decide && isAdmin">
            <Button
              :disabled="editActionDisabled(blocked, version) || !reviewReason.trim()"
              danger
              @click="decide(version, 'return')"
            >
              {{ $t('model-qr.returnReview') }}
            </Button>
            <Button
              :disabled="editActionDisabled(blocked, version)"
              type="primary"
              @click="decide(version, 'approve')"
            >
              {{ $t('model-qr.approveReview') }}
            </Button>
          </template>
          <Button
            v-if="editStale || editRecord.version > version"
            @click="refreshEditor"
          >
            {{ $t('catalog.reload') }}
          </Button>
        </div>
      </template>
    </template>
  </ContentEditorDrawer>
</template>
