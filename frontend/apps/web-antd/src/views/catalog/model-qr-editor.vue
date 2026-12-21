<script lang="ts" setup>
import type { MissingScanField, ModelQr } from '#/api/core/model-qr';

import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue';

import { RotateCw, SquareCheckBig, Trash2 } from '@vben/icons';

import { Alert, Button, Input, Popconfirm } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { getApiErrorCode, getApiErrorDetails } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import ContentEditorDrawer from './content-editor-drawer.vue';
import ModelQrCancelReview from './model-qr-cancel-review.vue';
import ModelQrPublicationRecords from './model-qr-publication-records.vue';
import ModelQrWithdrawal from './model-qr-withdrawal.vue';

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
const missingFields = ref<MissingScanField[]>([]);
const translationBlocked = ref(false);
const { error, persist, reset, saving, stale } = useCatalogEditor();
const qr = computed(() => target.value?.qr);
const reviewPending = computed(() => qr.value?.review_status === 'pending');
const withdrawalPending = computed(
  () =>
    qr.value?.withdrawal_review_status === 'pending' ||
    qr.value?.withdrawal_job_status === 'queued' ||
    qr.value?.withdrawal_job_status === 'running',
);
const withdrawalMessage = computed(() => {
  const item = qr.value;
  if (item?.withdrawal_review_status === 'pending')
    return $t('model-qr.withdrawalPending');
  if (withdrawalPending.value) return $t('model-qr.withdrawing');
  if (item?.withdrawal_review_status === 'returned')
    return $t('model-qr.withdrawalReturned');
  if (item?.withdrawal_job_status === 'failed')
    return $t('model-qr.withdrawalFailed');
  return '';
});
const readonly = computed(
  () =>
    !allows('model.qr.edit') ||
    reviewPending.value ||
    withdrawalPending.value ||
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
  clearPublicationIssues();
  editor.value?.open({ ...record, modelName: [record.modelName, record.qr.qr_name].filter(Boolean).join(' · '),
    id: record.qr.id, mode: 'qr' }, opener);
}

function refresh() {
  reset();
  clearPublicationIssues();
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

function clearPublicationIssues() {
  missingFields.value = [];
  translationBlocked.value = false;
}

function showPublicationIssues(reason: unknown) {
  const code = getApiErrorCode(reason);
  translationBlocked.value = [
    'SCAN_TRANSLATION_ENGLISH_REQUIRED',
    'SCAN_TRANSLATION_RUNNING',
    'SCAN_TRANSLATION_SOURCE_REQUIRED',
  ].includes(code ?? '');
  if (code !== 'SCAN_REQUIRED_FIELDS') return;
  const fields = getApiErrorDetails(reason)?.fields;
  if (Array.isArray(fields)) {
    missingFields.value = fields.filter(
      (field): field is MissingScanField =>
        field &&
        typeof field === 'object' &&
        ['key', 'label', 'section', 'section_label'].every(
          (key) => typeof field[key] === 'string',
        ),
    );
    if (missingFields.value.length)
      error.value = $t('scan-template.missingRequiredFields');
  }
}

function onDraftSaved() {
  if (missingFields.value.length || translationBlocked.value) reset();
  clearPublicationIssues();
  emit('saved');
}

function onTranslationsChanged() {
  if (translationBlocked.value) {
    reset();
    translationBlocked.value = false;
  }
  emit('saved');
}

async function publish(version: number) {
  const record = target.value;
  if (!record) return;
  clearPublicationIssues();
  await persist(
    () =>
      modelQrApi.publish(record.brandId, record.modelId, {
        ...record.qr,
        version,
      }),
    update,
    showPublicationIssues,
  );
}

async function submit(version: number) {
  const record = target.value;
  if (!record) return;
  clearPublicationIssues();
  await persist(
    () =>
      modelQrApi.submit(record.brandId, record.modelId, {
        ...record.qr,
        version,
      }),
    update,
    showPublicationIssues,
  );
}

async function decide(version: number, decision: 'approve' | 'return') {
  const record = target.value;
  const reason = reviewReason.value.trim();
  if (!record || (decision === 'return' && !reason)) return;
  clearPublicationIssues();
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
  clearPublicationIssues();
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

async function retryPublication() {
  const record = target.value;
  const jobId = record?.qr.retry_publication_job_id;
  if (!record || !jobId) return;
  clearPublicationIssues();
  await persist(
    () =>
      modelQrApi.retryPublication(
        record.brandId,
        record.modelId,
        record.qr.id,
        jobId,
      ),
    () =>
      update({
        ...record.qr,
        error: null,
        retry_publication_job_id: null,
        status: 'publishing',
      }),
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
    @saved="onDraftSaved"
    @translations-changed="onTranslationsChanged"
  >
    <template #qr-details="{ version }">
      <template v-if="qr">
        <Alert
          v-if="error || qr.error"
          :message="error || qr.error"
          type="error"
          show-icon
        >
          <template v-if="translationBlocked" #action>
            <Button size="small" @click="editor?.focusTranslations()">
              {{ $t('scan-translations.viewProgress') }}
            </Button>
          </template>
          <template v-if="missingFields.length" #description>
            <ul class="m-0 list-none p-0">
              <li
                v-for="field in missingFields"
                :key="`${field.section}.${field.key}`"
              >
                <Button
                  type="link"
                  class="!h-auto !px-0 text-left"
                  @click="editor?.focusRequiredField(field)"
                >
                  {{ editor?.describeRequiredField(field) ?? field.label }}
                </Button>
              </li>
            </ul>
          </template>
        </Alert>
        <Alert
          v-if="qr.review_status === 'returned' && qr.review_reason"
          :message="qr.review_reason"
          type="warning"
          show-icon
        />
        <Alert
          v-if="withdrawalMessage"
          :message="withdrawalMessage"
          :description="
            withdrawalPending
              ? undefined
              : qr.withdrawal_review_reason || qr.withdrawal_job_error || undefined
          "
          type="warning"
          show-icon
        />
        <Popconfirm
          v-if="isAdmin && qr.retry_publication_job_id && !withdrawalPending"
          :title="$t('model-qr.retryPublicationConfirm')"
          :disabled="saving"
          @confirm="retryPublication"
        >
          <Button :loading="saving" size="small">
            <template #icon>
              <RotateCw aria-hidden="true" class="size-4" />
            </template>
            {{ $t('model-qr.retryPublication') }}
          </Button>
        </Popconfirm>
        <Input.TextArea
          v-if="reviewPending && qr.can_decide && isAdmin"
          v-model:value="reviewReason"
          :aria-label="$t('model-qr.reviewReason')"
          :placeholder="$t('model-qr.reviewReason')"
          :maxlength="500"
          :rows="2"
        />
        <Button v-if="stale || qr.version > version" @click="refresh">
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </template>
    <template #qr-actions>
      <ModelQrPublicationRecords
        v-if="target && qr && (qr.published_at || reviewPending)"
        :key="qr.id"
        :brand-id="target.brandId"
        :model-id="target.modelId"
        :qr-id="qr.id"
        :reviewing="reviewPending"
        :rollback-allowed="
          isAdmin &&
          !reviewPending &&
          !withdrawalPending &&
          qr.status !== 'publishing'
        "
        @queued="refresh"
      />
    </template>
    <template #qr-before-save="{ version, blocked }">
      <ModelQrCancelReview
        v-if="qr && reviewPending"
        :qr="qr"
        :disabled="disabled(blocked, version)"
        @cancelled="update"
        @refresh="refresh"
      />
      <ModelQrWithdrawal
        v-else-if="target && qr?.withdrawal_can_request"
        :brand-id="target.brandId"
        :model-id="target.modelId"
        :qr="{ ...qr, version }"
        :disabled="disabled(blocked, version)"
        @requested="update"
        @refresh="refresh"
      />
      <Popconfirm
        v-else-if="qr && isAdmin && !reviewPending && !qr.withdrawal_required"
        :title="$t('model-qr.deleteConfirm')"
        :disabled="disabled(blocked, version)"
        @confirm="remove(version)"
      >
        <Button :disabled="disabled(blocked, version)" danger>
          <template #icon>
            <Trash2 aria-hidden="true" class="size-4" />
          </template>
          {{ $t('catalog.deleteModel') }}
        </Button>
      </Popconfirm>
    </template>
    <template #qr-after-save="{ version, blocked }">
      <template v-if="qr && !withdrawalPending">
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
          class="scan-review-submit"
          type="primary"
          @click="submit(version)"
        >
          <template #icon>
            <SquareCheckBig aria-hidden="true" class="size-4" />
          </template>
          {{ $t(isAdmin ? 'reviews.apply' : 'management-requests.submit') }}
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
      </template>
    </template>
  </ContentEditorDrawer>
</template>

<style scoped src="./scan-review-submit.css"></style>
