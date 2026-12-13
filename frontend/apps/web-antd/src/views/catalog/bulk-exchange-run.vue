<script setup lang="ts">
import type { TableColumnsType } from 'ant-design-vue';

import type { BulkArtifact, BulkExchangeRow } from '#/api/core/bulk-exchange';

import { computed, ref, watch } from 'vue';

import { ArrowLeft, Download, RotateCw } from '@vben/icons';

import { Alert, Button, Progress, Table, Tag } from 'ant-design-vue';

import { bulkExchangeApi } from '#/api/core/bulk-exchange';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { saveCsv } from './batch-intake-format';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPagination from './catalog-pagination.vue';
import { displayTime, useCatalogLoad } from './catalog-state';

const props = defineProps<{ runId: string }>();
const emit = defineEmits<{ back: []; imported: [] }>();
const key = computed(() => props.runId);
const task = useCatalogLoad(key, bulkExchangeApi.detail);
const run = task.data;
const page = ref(1);
const size = ref(20);
const downloading = ref<BulkArtifact['id']>();
const downloadError = ref('');
const confirmation = useCatalogEditor();
const waiting = computed(
  () =>
    run.value &&
    ['executing', 'pending', 'validating'].includes(run.value.status),
);
const percent = computed(() => {
  if (run.value?.status === 'succeeded') return 100;
  const summary = run.value?.summary;
  return summary?.total
    ? Math.min(100, Math.floor((100 * summary.processed) / summary.total))
    : 0;
});
const rowsKey = computed(() =>
  run.value?.status === 'invalid'
    ? ([run.value.id, page.value, size.value] as const)
    : undefined,
);
const rows = useCatalogLoad(rowsKey, ([id, current, pageSize], signal) =>
  bulkExchangeApi.rows(id, current, pageSize, signal),
);
const columns = computed<TableColumnsType<BulkExchangeRow>>(() => [
  { title: $t('bulk-exchange.sheet'), dataIndex: 'sheet_name', width: 120 },
  { title: $t('bulk-exchange.row'), dataIndex: 'source_row', width: 80 },
  { title: $t('bulk-exchange.status'), dataIndex: 'outcome', width: 96 },
  { title: $t('bulk-exchange.issue'), dataIndex: 'issues' },
]);

watch(
  [waiting, task.loading, task.error],
  ([inProgress, loading, error], _, cleanup) => {
    if (!inProgress || loading || error) return;
    const timer = window.setTimeout(task.reload, 1600);
    cleanup(() => window.clearTimeout(timer));
  },
);
watch(run, (current, previous) => {
  if (
    current?.operation === 'import' &&
    current.status === 'succeeded' &&
    previous?.status === 'executing'
  )
    emit('imported');
});

function reload() {
  confirmation.reset();
  task.reload();
}

async function applyImport() {
  const current = run.value;
  if (!current || current.status !== 'ready' || !current.validation_digest)
    return;
  await confirmation.persist(
    () =>
      bulkExchangeApi.confirm(
        current,
        confirmation.idempotencyKey({
          id: current.id,
          version: current.version,
        }),
      ),
    (updated) => {
      run.value = updated;
      if (updated.status === 'succeeded') emit('imported');
    },
  );
}

async function download(artifact: BulkArtifact) {
  if (downloading.value) return;
  downloading.value = artifact.id;
  downloadError.value = '';
  try {
    saveCsv(
      artifact.filename,
      await bulkExchangeApi.artifact(props.runId, artifact.id),
    );
  } catch (reason) {
    downloadError.value = getApiMessage(
      reason,
      $t('bulk-exchange.downloadFailed'),
    );
  } finally {
    downloading.value = undefined;
  }
}

const rowKey = (record: BulkExchangeRow) =>
  [record.sheet_name, record.source_row].join(':');
</script>

<template>
  <div class="grid min-w-0 gap-4 py-2">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <Button @click="emit('back')">
        <template #icon>
<ArrowLeft aria-hidden="true" class="size-4" />
</template>
        {{ $t('bulk-exchange.backToRuns') }}
      </Button>
      <Button :loading="task.loading.value" @click="reload">
        <template #icon>
<RotateCw aria-hidden="true" class="size-4" />
</template>
        {{ $t('catalog.reload') }}
      </Button>
    </div>
    <Alert
      v-if="
        task.error.value ||
        downloadError ||
        confirmation.error.value ||
        run?.error
      "
      :message="
        task.error.value ||
        downloadError ||
        confirmation.error.value ||
        run?.error
      "
      show-icon
      type="error"
    />
    <section
      v-if="run"
      class="grid gap-3 rounded-md border border-border bg-muted/30 p-4"
    >
      <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span class="font-medium">{{ $t(`bulk-exchange.operation.${ run.operation}`) }} ·
          {{ $t(`bulk-exchange.dataset.${ run.dataset}`) }}</span>
        <Tag>{{ $t(`bulk-exchange.state.${ run.status}`) }}</Tag>
        <time class="text-muted-foreground">{{
          displayTime(run.created_at)
        }}</time>
      </div>
      <div class="flex flex-wrap gap-x-5 gap-y-2 text-sm">
        <span>{{
          $t('bulk-exchange.total', { count: run.summary.total })
        }}</span>
        <template v-if="run.operation === 'import'">
          <span>{{
            $t('bulk-exchange.valid', { count: run.summary.valid })
          }}</span>
          <span>{{
            $t('bulk-exchange.duplicates', { count: run.summary.duplicates })
          }}</span>
          <span>{{
            $t('bulk-exchange.invalid', { count: run.summary.invalid })
          }}</span>
        </template>
        <span v-if="run.status !== 'ready'">{{
          $t('bulk-exchange.processed', { count: run.summary.processed })
        }}</span>
      </div>
      <Progress v-if="waiting" :percent="percent" status="active" />
      <Alert
        v-if="run.status === 'ready'"
        :message="$t('bulk-exchange.readyHelp')"
        type="success"
        show-icon
      />
      <Alert
        v-if="run.status === 'invalid'"
        :message="$t('bulk-exchange.invalidHelp')"
        type="warning"
        show-icon
      />
      <div v-if="run.artifacts.length" class="grid gap-2">
        <div
          v-for="artifact in run.artifacts"
          :key="artifact.id"
          class="flex flex-wrap items-center gap-x-3 gap-y-1"
        >
          <Button
            :loading="downloading === artifact.id"
            @click="download(artifact)"
          >
            <template #icon>
<Download aria-hidden="true" class="size-4" />
</template>
            {{
              $t(
                artifact.id === 'errors'
                  ? 'bulk-exchange.downloadErrors'
                  : 'bulk-exchange.downloadData',
              )
            }}
          </Button>
          <span class="break-all text-sm text-muted-foreground">{{
            artifact.filename
          }}</span>
          <span
            v-if="artifact.expires_at"
            class="text-sm text-muted-foreground"
            >{{
              $t('bulk-exchange.expires', {
                time: displayTime(artifact.expires_at),
              })
            }}</span>
        </div>
      </div>
    </section>
    <Alert
      v-if="rows.error.value"
      :message="rows.error.value"
      type="error"
      show-icon
    />
    <div
      v-if="rowsKey"
      class="overflow-hidden rounded-lg border border-border bg-card"
    >
      <Table
        :columns="columns"
        :data-source="rows.data.value?.items ?? []"
        :loading="rows.loading.value"
        :pagination="false"
        :row-key="rowKey"
        :scroll="{ x: 600 }"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <Tag
            v-if="column.dataIndex === 'outcome'"
            :color="record.outcome === 'duplicate' ? 'gold' : 'red'"
          >
            {{ $t(`bulk-exchange.outcome.${ record.outcome}`) }}
          </Tag>
          <ul
            v-else-if="column.dataIndex === 'issues'"
            class="m-0 list-none p-0"
          >
            <li
              v-for="(issue, index) in record.issues"
              :key="index"
              class="break-words"
            >
              <span v-if="issue.field" class="font-medium">{{ issue.field }} · </span>{{ issue.message }}
            </li>
          </ul>
        </template>
      </Table>
      <CatalogPagination
        v-if="rows.data.value"
        :current="page"
        :page-size="size"
        :total="rows.data.value.total"
        @change="
          (current, pageSize) => {
            page = current;
            size = pageSize;
          }
        "
      />
    </div>
    <div v-if="run?.status === 'ready'" class="flex justify-end">
      <Button
        type="primary"
        :loading="confirmation.saving.value"
        :disabled="confirmation.stale.value"
        @click="applyImport"
      >
        {{ $t('bulk-exchange.confirm') }}
      </Button>
    </div>
  </div>
</template>
