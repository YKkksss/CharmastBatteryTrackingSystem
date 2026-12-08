<script lang="ts" setup>
import type { ModelQr } from '#/api/core/model-qr';

import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue';

import { Alert, Button, Input, Popconfirm } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import ContentEditorDrawer from './content-editor-drawer.vue';

interface EditorTarget {
  brandCode: string;
  brandId: string;
  brandName: string;
  modelId: string;
  modelName: string;
  qr: ModelQr;
}

const props = defineProps<{ items?: ModelQr[] }>();
const emit = defineEmits<{ removed: [id: string]; saved: [] }>();
const { administrator: isAdmin, allows } = useStaffPermissions();
const editor = useTemplateRef('editor');
const target = shallowRef<EditorTarget>();
const reviewReason = ref('');
const { error, persist, reset, saving, stale } = useCatalogEditor();
const qr = computed(() => target.value?.qr);
const reviewPending = computed(() => qr.value?.review_status === 'pending');
const readonly = computed(
  () =>
    !allows('model.qr.edit') ||
    reviewPending.value ||
    qr.value?.status === 'publishing',
);

watch(
  () => props.items,
  (items) => {
    const item = items?.find(({ id }) => id === qr.value?.id);
    if (item && target.value) target.value = { ...target.value, qr: item };
  },
);

function open(record: EditorTarget, opener?: HTMLElement) {
  target.value = record;
  reset();
  reviewReason.value = '';
  editor.value?.open({ ...record, id: record.qr.id, mode: 'qr' }, opener);
}

function refresh() {
  reset();
  emit('saved');
  void editor.value?.reload();
}

function disabled(blocked: boolean, version: number) {
  return (
    !qr.value ||
    blocked ||
    !version ||
    qr.value.version > version ||
    saving.value ||
    stale.value ||
    qr.value.status === 'publishing'
  );
}

function update(updated: ModelQr) {
  if (target.value && target.value.qr.id === updated.id) {
    target.value = { ...target.value, qr: updated };
    reviewReason.value = '';
  }
  emit('saved');
}

async function publish(version: number) {
  const record = target.value;
  if (!record) return;
  await persist(
    () =>
      modelQrApi.publish(record.brandId, record.modelId, {
        ...record.qr,
        version,
      }),
    update,
  );
}

async function submit(version: number) {
  const record = target.value;
  if (!record) return;
  await persist(
    () =>
      modelQrApi.submit(record.brandId, record.modelId, {
        ...record.qr,
        version,
      }),
    update,
  );
}

async function decide(version: number, decision: 'approve' | 'return') {
  const record = target.value;
  const reason = reviewReason.value.trim();
  if (!record || (decision === 'return' && !reason)) return;
  await persist(
    () =>
      modelQrApi.decide(
        record.brandId,
        record.modelId,
        { ...record.qr, version },
        decision,
        reason,
      ),
    update,
  );
}

async function remove(version: number) {
  const record = target.value;
  if (!record) return;
  await persist(
    () =>
      modelQrApi.remove(record.brandId, record.modelId, {
        ...record.qr,
        version,
      }),
    () => {
      void editor.value?.close();
      target.value = undefined;
      emit('removed', record.qr.id);
    },
  );
}

defineExpose({ open });
</script>

<template>
  <ContentEditorDrawer
    ref="editor"
    :qr-busy="saving"
    :qr-readonly="readonly"
    :qr-review-pending="reviewPending"
    @saved="emit('saved')"
  >
    <template #qr-actions="{ version, blocked }">
      <template v-if="qr">
        <Alert
          v-if="error || qr.error"
          :message="error || qr.error"
          type="error"
          show-icon
        />
        <Alert
          v-if="qr.review_status === 'returned' && qr.review_reason"
          :message="qr.review_reason"
          type="warning"
          show-icon
        />
        <Input.TextArea
          v-if="reviewPending && qr.can_decide && isAdmin"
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
            :disabled="disabled(blocked, version)"
            @confirm="remove(version)"
          >
            <Button :disabled="disabled(blocked, version)" danger>
              {{ $t('catalog.deleteModel') }}
            </Button>
          </Popconfirm>
          <Popconfirm
            v-if="isAdmin && !qr.review_required"
            :title="$t('model-qr.publishConfirm')"
            :disabled="disabled(blocked, version)"
            @confirm="publish(version)"
          >
            <Button :disabled="disabled(blocked, version)" type="primary">
              {{ $t('model-qr.publish') }}
            </Button>
          </Popconfirm>
          <Button
            v-if="
              qr.review_required && allows('model.qr.submit') && !reviewPending
            "
            :disabled="
              disabled(blocked, version) ||
              (!qr.unpublished_changes && version === qr.version)
            "
            type="primary"
            @click="submit(version)"
          >
            {{ $t('model-qr.submitReview') }}
          </Button>
          <template v-if="reviewPending && qr.can_decide && isAdmin">
            <Button
              :disabled="disabled(blocked, version) || !reviewReason.trim()"
              danger
              @click="decide(version, 'return')"
            >
              {{ $t('model-qr.returnReview') }}
            </Button>
            <Button
              :disabled="disabled(blocked, version)"
              type="primary"
              @click="decide(version, 'approve')"
            >
              {{ $t('model-qr.approveReview') }}
            </Button>
          </template>
          <Button v-if="stale || qr.version > version" @click="refresh">
            {{ $t('catalog.reload') }}
          </Button>
        </div>
      </template>
    </template>
  </ContentEditorDrawer>
</template>
