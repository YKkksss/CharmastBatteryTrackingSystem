<script lang="ts" setup>
import type { QrPurpose } from '#/api/core/qr';

import { computed, onDeactivated, ref, watch } from 'vue';

import { Download, QrCode, RotateCw } from '@vben/icons';
import { Alert, Button, Modal, Spin, Tag } from 'ant-design-vue';

import { canPreprintLink, qrApi } from '#/api/core/qr';
import { getApiErrorCode, getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { displayTime, useCatalogLoad } from './catalog-state';

const batchId = ref<string>();
const issuedPreview = ref('');
const emit = defineEmits<{ generated: [] }>();
const requestedRun = ref<{ id: string; purpose: QrPurpose }>();
const confirmingHost = ref('');
const submitting = ref(false);
const submitError = ref('');
const previewFailed = ref(false);
let requestKey = '';
let submittedMode = '';

const {
  data: details,
  error: detailsError,
  loading: checking,
  reload: reloadDetails,
} = useCatalogLoad(batchId, qrApi.link);
const link = computed(() => details.value?.link);
const runId = computed(
  () =>
    requestedRun.value?.id ??
    (link.value?.blocked_reason === null
      ? details.value?.single_run_id
      : null) ??
    details.value?.preprint_run_id ??
    undefined,
);
const {
  data: run,
  error: runError,
  loading: loadingRun,
  reload: reloadRun,
} = useCatalogLoad(runId, qrApi.run);
const preprintActive = computed(
  () =>
    (run.value?.purpose ?? requestedRun.value?.purpose) === 'preprint' ||
    (Boolean(runId.value) && runId.value === details.value?.preprint_run_id),
);
const busy = computed(
  () =>
    submitting.value ||
    (Boolean(runId.value) &&
      !runError.value &&
      (!run.value ||
        run.value.state === 'queued' ||
        run.value.state === 'running')),
);
const canGenerate = computed(
  () =>
    !checking.value &&
    !detailsError.value &&
    !runError.value &&
    link.value?.blocked_reason === null &&
    !busy.value,
);
const preprintHost = computed(() =>
  link.value && canPreprintLink(link.value) ? link.value.preprint_host : '',
);
const canPreprint = computed(
  () =>
    Boolean(link.value?.blocked_reason) &&
    Boolean(preprintHost.value) &&
    !checking.value &&
    !detailsError.value &&
    !busy.value,
);
const preview = computed(() =>
  run.value?.state === 'succeeded' &&
  Boolean(run.value.artifacts.some(({ id }) => id === 'batch.png')) &&
  !runError.value &&
  !previewFailed.value
    ? qrApi.preview(run.value.id)
    : '',
);
const imageSource = computed(
  () => preview.value || (!previewFailed.value ? issuedPreview.value : ''),
);
const downloads = [
  { id: 'batch.png', label: 'qr.png' },
  { id: 'batch.svg', label: 'qr.svg' },
] as const;

watch(
  [run, loadingRun, runError],
  ([current, loading, error], _, onCleanup) => {
    if (
      !loading &&
      !error &&
      current &&
      ['queued', 'running'].includes(current.state)
    ) {
      const timer = window.setTimeout(reloadRun, 1600);
      onCleanup(() => window.clearTimeout(timer));
    }
  },
);

onDeactivated(reset);
watch(run, (current) => {
  if (
    current?.id === requestedRun.value?.id &&
    current?.state === 'succeeded'
  ) {
    emit('generated');
  }
});

function reset() {
  batchId.value = undefined;
  issuedPreview.value = '';
  requestedRun.value = undefined;
  submitError.value = '';
  previewFailed.value = false;
  confirmingHost.value = '';
  requestKey = '';
  submittedMode = '';
}

function open(id: string, image?: string) {
  reset();
  issuedPreview.value = image ?? '';
  batchId.value = id;
}

function close() {
  if (!submitting.value) reset();
}

function recheck() {
  submitError.value = '';
  previewFailed.value = false;
  confirmingHost.value = '';
  requestedRun.value = undefined;
  reloadDetails();
  reloadRun();
}

async function generate(purpose: QrPurpose = 'publication') {
  const id = batchId.value;
  const host = confirmingHost.value;
  if (!id) return;
  if (purpose === 'preprint') {
    if (!canPreprint.value || !host || host !== preprintHost.value) return;
  } else if (!canGenerate.value) {
    return;
  }
  submitting.value = true;
  submitError.value = '';
  const mode = purpose === 'preprint' ? host : purpose;
  if (submittedMode !== mode) requestKey = '';
  submittedMode = mode;
  requestKey ||= crypto.randomUUID();
  try {
    const { resource_id: next } = await qrApi.create(
      [id],
      'single',
      requestKey,
      purpose === 'preprint'
        ? { confirmed_hosts: { [id]: host }, purpose }
        : undefined,
    );
    if (batchId.value === id) {
      previewFailed.value = false;
      requestedRun.value = { id: next, purpose };
      confirmingHost.value = '';
      requestKey = '';
      if (purpose === 'preprint') reloadDetails();
    }
  } catch (reason) {
    if (batchId.value === id) {
      submitError.value = getApiMessage(reason, $t('qr.exportFailed'));
      if (
        purpose === 'preprint' ||
        getApiErrorCode(reason) === 'QR_NOT_READY'
      ) {
        confirmingHost.value = '';
        reloadDetails();
      }
    }
  } finally {
    submitting.value = false;
  }
}

defineExpose({ open });
</script>

<template>
  <Modal
    :open="Boolean(batchId)"
    :title="$t('qr.batchQrTitle')"
    :closable="!submitting"
    :keyboard="!submitting"
    :mask-closable="!submitting"
    centered
    width="min(544px, calc(100vw - 2rem))"
    @cancel="close"
  >
    <div class="flex flex-col gap-4">
      <Alert
        v-if="detailsError"
        :message="detailsError"
        show-icon
        type="error"
      />
      <div
        v-else-if="checking && !link"
        class="grid min-h-32 place-items-center"
      >
        <Spin />
      </div>
      <template v-else-if="link">
        <Alert
          v-if="details?.test_only"
          :message="$t('qr.testOnly')"
          show-icon
          type="warning"
        />
        <dl
          class="m-0 grid grid-cols-2 gap-x-4 gap-y-3 rounded-md border border-border bg-muted/30 px-4 py-3"
        >
          <div class="min-w-0">
            <dt class="text-xs text-muted-foreground">
              {{ $t('catalog.brand') }}
            </dt>
            <dd class="m-0 mt-0.5 break-words">{{ link.brand_name }}</dd>
          </div>
          <div class="min-w-0">
            <dt class="text-xs text-muted-foreground">
              {{
                $t(link.color_label ? 'qr.modelColor' : 'catalog.brandModel')
              }}
            </dt>
            <dd class="m-0 mt-0.5 break-words">
              {{
                [link.product_label, link.color_label]
                  .filter(Boolean)
                  .join(' / ')
              }}
            </dd>
          </div>
          <div class="min-w-0">
            <dt class="text-xs text-muted-foreground">
              {{ $t('catalog.batchCode') }}
            </dt>
            <dd class="m-0 mt-0.5 break-words">{{ link.batch_code }}</dd>
          </div>
          <div class="min-w-0">
            <dt class="text-xs text-muted-foreground">
              {{ $t('catalog.batchMonth') }}
            </dt>
            <dd class="m-0 mt-0.5 break-words">{{ link.manufacture_month }}</dd>
          </div>
        </dl>
        <Alert
          v-if="link.blocked_reason && !confirmingHost && !preprintActive"
          :message="$t('qr.block.' + link.blocked_reason)"
          show-icon
          type="warning"
        />
        <Alert
          v-if="confirmingHost || preprintActive"
          :message="
            $t(
              confirmingHost
                ? 'qr.preprint.confirmHint'
                : 'qr.preprint.pending',
            )
          "
          show-icon
          type="warning"
        />
        <div
          v-if="confirmingHost || (canPreprint && !preview)"
          class="break-all text-sm text-muted-foreground"
        >
          {{
            $t('qr.preprint.domain', {
              host: confirmingHost || preprintHost,
            })
          }}
        </div>
        <Alert
          v-if="runError || submitError"
          :message="runError || submitError"
          show-icon
          type="error"
        />
        <Alert
          v-if="run?.state === 'failed'"
          :message="$t('qr.errorCode', { code: run.last_error ?? '—' })"
          show-icon
          type="error"
        />
        <Alert
          v-if="run?.expired"
          :message="$t('qr.batchExpired')"
          show-icon
          type="warning"
        />
        <Alert
          v-if="previewFailed"
          :message="$t('qr.previewFailed')"
          show-icon
          type="error"
        />
        <div
          v-if="busy"
          class="flex items-center gap-3 rounded-md border border-border p-4"
          role="status"
        >
          <Spin size="small" />
          <span>{{
            $t(run?.state === 'queued' ? 'qr.job.queued' : 'qr.job.running')
          }}</span>
        </div>
        <div v-else-if="imageSource" class="flex flex-col items-center gap-3">
          <img
            :src="imageSource"
            :alt="$t('qr.previewAlt')"
            class="block size-48 max-w-full rounded-md border border-border bg-white object-contain sm:size-52"
            @error="previewFailed = true"
          />
          <Tag color="success" class="m-0">{{
            $t(
              preprintActive || link.preprinted_at
                ? 'qr.preprint.verified'
                : 'qr.job.succeeded',
            )
          }}</Tag>
          <span
            v-if="run?.expires_at"
            class="text-center text-xs text-muted-foreground"
          >
            {{
              $t('qr.downloadExpires', { time: displayTime(run.expires_at) })
            }}
          </span>
        </div>
        <p
          v-else-if="!run && !runError && !link.blocked_reason"
          class="m-0 text-sm text-muted-foreground"
        >
          {{ $t('qr.confirmCopy', { count: 1 }) }}
        </p>
        <div v-if="link.qr_url">
          <div class="mb-1 text-xs text-muted-foreground">
            {{ $t('qr.targetUrl') }}
          </div>
          <div class="break-all text-sm">{{ link.qr_url }}</div>
        </div>
      </template>
    </div>
    <template #footer>
      <div class="flex flex-wrap items-center justify-end gap-x-2 gap-y-2">
        <template v-if="confirmingHost">
          <Button :disabled="submitting" @click="confirmingHost = ''">
            {{ $t('catalog.cancel') }}
          </Button>
          <Button
            type="primary"
            :disabled="
              (!canPreprint || confirmingHost !== preprintHost) && !submitting
            "
            :loading="submitting"
            @click="generate('preprint')"
          >
            <template #icon
              ><QrCode aria-hidden="true" class="size-4"
            /></template>
            {{ $t('qr.preprint.confirmButton') }}
          </Button>
        </template>
        <template v-else>
          <Button :disabled="submitting" @click="close">{{
            $t('qr.close')
          }}</Button>
          <Button
            v-if="detailsError || runError || (link?.blocked_reason && !runId)"
            :loading="checking"
            @click="recheck"
          >
            <template #icon
              ><RotateCw aria-hidden="true" class="size-4"
            /></template>
            {{ $t('catalog.reload') }}
          </Button>
          <template v-if="preview && run">
            <Button
              v-for="file in downloads"
              :key="file.id"
              :href="qrApi.artifact(run.id, file.id)"
              :type="file.id === 'batch.png' ? 'primary' : 'default'"
              rel="noopener"
              target="_blank"
            >
              <template #icon
                ><Download aria-hidden="true" class="size-4"
              /></template>
              {{ $t(file.label) }}
            </Button>
          </template>
          <Button
            v-if="(canGenerate && (!preview || preprintActive)) || submitting"
            type="primary"
            :loading="submitting"
            @click="generate()"
          >
            <template #icon
              ><QrCode aria-hidden="true" class="size-4"
            /></template>
            {{
              $t(
                run?.state === 'failed' || run?.expired || previewFailed
                  ? 'qr.retry'
                  : 'qr.createExport',
              )
            }}
          </Button>
          <Button
            v-if="canPreprint && !preview"
            type="primary"
            @click="confirmingHost = preprintHost"
          >
            <template #icon
              ><QrCode aria-hidden="true" class="size-4"
            /></template>
            {{ $t('qr.preprint.single') }}
          </Button>
        </template>
      </div>
    </template>
  </Modal>
</template>
