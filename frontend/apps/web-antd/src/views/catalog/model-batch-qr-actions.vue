<script lang="ts" setup>
import type { BatchLink, QrPurpose } from '#/api/core/qr';

import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue';

import { Download, QrCode, RotateCw } from '@vben/icons';
import { Alert, Button, Modal, Spin } from 'ant-design-vue';

import {
  canPreprintLink,
  maxQrBatches,
  preprintOptions,
  qrApi,
} from '#/api/core/qr';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { useCatalogLoad } from './catalog-state';

type Action = 'export' | 'generate';

const props = defineProps<{ brandId: string; modelId: string }>();
const emit = defineEmits<{ generated: [] }>();
const action = ref<Action>();
const rows = shallowRef<BatchLink[]>([]);
const purpose = ref<QrPurpose>('preprint');
const jobId = ref<string>();
const loadingRows = ref(false);
const submitting = ref(false);
const testOnly = ref(false);
const actionError = ref('');
let selectionRequest: AbortController | undefined;
let requestKey = '';
onScopeDispose(() => selectionRequest?.abort());

const {
  data: run,
  error: runError,
  reload: reloadRun,
} = useCatalogLoad(jobId, qrApi.run);
const title = computed(() =>
  $t(
    action.value === 'generate'
      ? 'qr.generateModelBatches'
      : 'qr.exportModelBatches',
  ),
);
const hosts = computed(() => [
  ...new Set(rows.value.flatMap((row) => row.preprint_host || [])),
]);
const busy = computed(
  () =>
    submitting.value ||
    Boolean(
      jobId.value &&
      !runError.value &&
      (!run.value ||
        run.value.state === 'queued' ||
        run.value.state === 'running'),
    ),
);
const zipUrl = computed(() => {
  const result = run.value;
  return result?.state === 'succeeded' &&
    !result.expired &&
    result.artifacts.some((file) => file.id === 'qr-export.zip')
    ? qrApi.artifact(result.id, 'qr-export.zip')
    : '';
});

watch(run, (current, previous, onCleanup) => {
  if (current?.state === 'queued' || current?.state === 'running') {
    const timer = window.setTimeout(reloadRun, 1600);
    onCleanup(() => window.clearTimeout(timer));
  }
  if (current?.state === 'succeeded' && previous?.state !== current.state)
    emit('generated');
});

async function prepare(next: Action) {
  if (action.value) return;
  action.value = next;
  rows.value = [];
  jobId.value = undefined;
  actionError.value = '';
  loadingRows.value = true;
  testOnly.value = false;
  requestKey = '';
  const request = new AbortController();
  selectionRequest = request;
  try {
    const matched = new Map<string, BatchLink>();
    for (let page = 1; ; page += 1) {
      const result = await qrApi.links(
        {
          brand_id: props.brandId,
          model_id: props.modelId,
          page,
          page_size: 100,
          qr_action: next,
        },
        request.signal,
      );
      if (request.signal.aborted) return;
      testOnly.value = result.test_only;
      if (result.total > maxQrBatches) {
        actionError.value = $t('qr.selectionLimit', { count: maxQrBatches });
        return;
      }
      for (const row of result.items) matched.set(row.batch_id, row);
      if (!result.items.length || result.page_size * page >= result.total)
        break;
    }
    const eligible = [...matched.values()];
    purpose.value =
      next === 'export' &&
      eligible.every(
        (row) =>
          row.blocked_reason === null && row.verification_status === 'passed',
      )
        ? 'publication'
        : 'preprint';
    if (purpose.value === 'preprint' && !eligible.every(canPreprintLink)) {
      actionError.value = $t('qr.exportFailed');
      return;
    }
    rows.value = eligible;
  } catch (reason) {
    if (!request.signal.aborted)
      actionError.value = getApiMessage(reason, $t('catalog.loadFailed'));
  } finally {
    if (!request.signal.aborted) loadingRows.value = false;
  }
}

function close() {
  if (busy.value) return;
  selectionRequest?.abort();
  action.value = undefined;
  jobId.value = undefined;
  loadingRows.value = false;
}

async function submit() {
  if (busy.value || !rows.value.length || jobId.value) return;
  submitting.value = true;
  actionError.value = '';
  try {
    requestKey ||= crypto.randomUUID();
    const result = await qrApi.create(
      rows.value.map((row) => row.batch_id),
      'package',
      requestKey,
      purpose.value === 'preprint' ? preprintOptions(rows.value) : undefined,
    );
    jobId.value = result.resource_id;
  } catch (reason) {
    actionError.value = getApiMessage(reason, $t('qr.exportFailed'));
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <Button @click="prepare('generate')">
    <template #icon><QrCode aria-hidden="true" class="size-4" /></template>
    {{ $t('qr.generateModelBatches') }}
  </Button>
  <Button @click="prepare('export')">
    <template #icon><Download aria-hidden="true" class="size-4" /></template>
    {{ $t('qr.exportModelBatches') }}
  </Button>
  <Modal
    :open="Boolean(action)"
    :title="title"
    :closable="!busy"
    :keyboard="!busy"
    :mask-closable="!busy"
    centered
    width="min(560px, calc(100vw - 2rem))"
    @cancel="close"
  >
    <div class="flex flex-col gap-4">
      <Alert
        v-if="actionError || runError"
        :message="actionError || runError"
        show-icon
        type="error"
      />
      <Alert
        v-if="testOnly"
        :message="$t('qr.testOnly')"
        show-icon
        type="warning"
      />
      <div
        v-if="loadingRows || busy"
        class="flex items-center gap-3 py-3"
        role="status"
      >
        <Spin size="small" />
        <span>
          {{
            run
              ? $t('qr.processed', { count: run.processed, total: run.total })
              : $t(loadingRows ? 'qr.loadingModelBatches' : 'qr.job.queued')
          }}
        </span>
      </div>
      <template v-else-if="run">
        <Alert
          v-if="run.state === 'succeeded'"
          :message="
            $t('qr.processed', { count: run.processed, total: run.total })
          "
          :description="
            $t(
              action === 'generate'
                ? 'qr.preprint.pending'
                : 'qr.job.succeeded',
            )
          "
          show-icon
          type="success"
        />
        <Alert
          v-else-if="run.state === 'failed'"
          :message="$t('qr.errorCode', { code: run.last_error || '—' })"
          show-icon
          type="error"
        />
      </template>
      <template v-else-if="!jobId && rows.length">
        <Alert
          v-if="purpose === 'preprint'"
          :message="$t('qr.preprint.confirmHint')"
          show-icon
          type="warning"
        />
        <p class="m-0 text-sm">
          {{
            $t(
              action === 'generate'
                ? 'qr.preprint.selection'
                : 'qr.confirmCopy',
              { count: rows.length },
            )
          }}
        </p>
        <div
          v-if="purpose === 'preprint'"
          class="flex flex-col gap-1 text-sm text-muted-foreground"
        >
          <span v-for="host in hosts" :key="host" class="break-all">{{
            $t('qr.preprint.domain', { host })
          }}</span>
        </div>
      </template>
      <p
        v-else-if="!actionError && !jobId"
        class="m-0 py-2 text-sm text-muted-foreground"
      >
        {{
          $t(
            action === 'generate'
              ? 'qr.noModelBatchesToGenerate'
              : 'qr.noModelBatchesToExport',
          )
        }}
      </p>
    </div>
    <template #footer>
      <div class="flex flex-wrap justify-end gap-2">
        <Button :disabled="busy" @click="close">{{ $t('qr.close') }}</Button>
        <Button v-if="runError" @click="reloadRun">
          <template #icon
            ><RotateCw aria-hidden="true" class="size-4"
          /></template>
          {{ $t('catalog.reload') }}
        </Button>
        <Button
          v-if="!jobId && !loadingRows && rows.length"
          type="primary"
          :loading="submitting"
          @click="submit"
        >
          {{
            $t(
              purpose === 'preprint'
                ? 'qr.preprint.confirmButton'
                : 'qr.createExport',
            )
          }}
        </Button>
        <Button
          v-if="zipUrl"
          :href="zipUrl"
          rel="noopener"
          target="_blank"
          type="primary"
        >
          <template #icon
            ><Download aria-hidden="true" class="size-4"
          /></template>
          {{ $t('qr.zip') }}
        </Button>
      </div>
    </template>
  </Modal>
</template>
