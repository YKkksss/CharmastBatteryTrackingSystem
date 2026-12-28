<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { QrItem, QrSampleStatus } from '#/api/core/qr';

import { computed, onActivated, onDeactivated, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { ArrowLeft, Download, RotateCw } from '@vben/icons';
import { $te } from '@vben/locales';

import {
  Alert,
  Button,
  Card,
  Select,
  Space,
  Spin,
  Table,
  Tag,
} from 'ant-design-vue';

import { modelQrApi, modelQrExportFormats } from '#/api/core/model-qr';
import { qrApi } from '#/api/core/qr';
import { getApiMessage } from '#/api/request';
import StaffPage from '#/components/staff-page.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPagination from './catalog-pagination.vue';
import { displayTime, paramText, useCatalogLoad } from './catalog-state';

const route = useRoute();
const router = useRouter();
const { administrator, allows, allowsPage } = useStaffPermissions();
const active = ref(true);
const retrying = ref(false);
const retryError = ref('');
let retryKey = '';
const page = ref(1);
const pageSize = ref(20);
const decodeStatus = ref<'failed' | 'passed'>();
const sampleStatus = ref<QrSampleStatus>();
const id = computed(() =>
  active.value ? paramText(route.params.jobId) || undefined : undefined,
);
const { data: job, error, loading, reload } = useCatalogLoad(id, qrApi.run);
const isModelRun = computed(() => Boolean(job.value?.qr_ids?.length));
const canDownload = computed(() => {
  const current = job.value;
  if (!current) return false;
  if (isModelRun.value) return allows('qr.export.bulk');
  if (current.purpose === 'preprint' && !administrator.value) return false;
  return allows(
    current.delivery === 'single' ? 'qr.export.single' : 'qr.export.bulk',
  );
});
const canRetry = computed(() =>
  Boolean(
    canDownload.value &&
    job.value &&
    (job.value.state === 'failed' ||
      job.value.expired ||
      job.value.requires_regeneration) &&
    (isModelRun.value ||
      job.value.purpose !== 'preprint' ||
      job.value.confirmed_hosts),
  ),
);
const itemsKey = computed(() =>
  id.value &&
  job.value &&
  (job.value.state === 'succeeded' || job.value.processed > 0)
    ? ([
        id.value,
        page.value,
        pageSize.value,
        decodeStatus.value,
        sampleStatus.value,
      ] as const)
    : undefined,
);
const items = useCatalogLoad(
  itemsKey,
  ([jobId, current, size, decode, sample], signal) =>
    qrApi.items(
      jobId,
      {
        decode_status: decode,
        page: current,
        page_size: size,
        sample_status: sample,
      },
      signal,
    ),
);
const returnToModels = computed(
  () =>
    (route.query.from === 'models' && allowsPage('page.models')) ||
    !allowsPage('page.links'),
);
const back = computed(() =>
  returnToModels.value
    ? { name: 'CatalogModelsHome', query: { brand: route.query.brand } }
    : { name: 'CatalogLinksHome', query: route.query },
);
const decodeOptions = computed(() =>
  (['passed', 'failed'] as const).map((value) => ({
    label: $t('qr.check.' + value),
    value,
  })),
);
const sampleOptions = computed(() =>
  (['passed', 'failed', 'not_sampled', 'pending_publication'] as const).map(
    (value) => ({ label: $t('qr.check.' + value), value }),
  ),
);
const columns = computed<TableColumnsType<QrItem>>(() => [
  { title: $t('catalog.brand'), dataIndex: 'brand', width: 124 },
  {
    title: $t(isModelRun.value ? 'catalog.model' : 'qr.modelColor'),
    key: 'identity',
    width: 165,
  },
  ...(isModelRun.value
    ? []
    : [{ title: $t('catalog.batchCode'), key: 'batch', width: 145 }]),
  { title: $t('qr.pngDecode'), key: 'png_status', width: 110 },
  { title: $t('qr.svgDecode'), key: 'svg_status', width: 110 },
  { title: $t('qr.sample'), key: 'sample_status', width: 225 },
  { title: $t('qr.targetUrl'), key: 'url', width: 290 },
]);
const artifactLabels = {
  'batch.png': 'qr.png',
  'batch.svg': 'qr.svg',
  'batch.pdf': 'qr.pdf',
  'manifest.csv': 'qr.csv',
  'manifest.xlsx': 'qr.xlsx',
  'qr-export.zip': 'qr.zip',
  'verification.json': 'qr.verificationReport',
};
const colorForState = {
  failed: 'error',
  queued: 'default',
  running: 'processing',
  succeeded: 'success',
};

onActivated(() => (active.value = true));
onDeactivated(() => (active.value = false));
watch(id, () => {
  page.value = 1;
  decodeStatus.value = undefined;
  sampleStatus.value = undefined;
  retryKey = '';
  retryError.value = '';
});
watch([decodeStatus, sampleStatus], () => (page.value = 1));
watch(
  [job, loading, active, error],
  ([current, busy, visible, failed], _, onCleanup) => {
    if (
      !visible ||
      busy ||
      failed ||
      !current ||
      !['queued', 'running'].includes(current.state)
    )
      return;
    const timer = window.setTimeout(reload, 1800);
    onCleanup(() => window.clearTimeout(timer));
  },
);

function checkStatus(
  record: Pick<QrItem, 'png_status' | 'sample_status' | 'svg_status'>,
  key: string,
) {
  if (key === 'png_status') return record.png_status;
  if (key === 'svg_status') return record.svg_status;
  return record.sample_status;
}

function sampleError(record: QrItem) {
  return (
    record.online_error ||
    (record.sample_status === 'failed' &&
      (record.sample_note || record.error)) ||
    undefined
  );
}

function errorMessage(code: string | undefined) {
  if (!code) return '';
  const key = `qr.failure.${code}`;
  return $te(key) ? $t(key) : $t('qr.errorCode', { code });
}

async function retry() {
  const current = job.value;
  if (!current || !canRetry.value || retrying.value) return;
  retrying.value = true;
  retryError.value = '';
  retryKey ||= crypto.randomUUID();
  try {
    const { resource_id: next } = current.qr_ids?.length
      ? await modelQrApi.createExport(
          current.qr_ids,
          current.formats ?? modelQrExportFormats,
          current.size ?? '10',
          retryKey,
        )
      : await qrApi.create(
          current.batch_ids,
          current.delivery,
          retryKey,
          current.purpose === 'preprint' && current.confirmed_hosts
            ? { confirmed_hosts: current.confirmed_hosts, purpose: 'preprint' }
            : undefined,
        );
    await router.push({
      name: 'CatalogQrExport',
      params: { jobId: next },
      query: route.query,
    });
  } catch (reason) {
    retryError.value = getApiMessage(reason, $t('qr.exportFailed'));
  } finally {
    retrying.value = false;
  }
}
</script>

<template>
  <StaffPage>
    <div class="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <Button
          type="link"
          :href="$router.resolve(back).href"
          class="!mb-2 !px-0"
          @click.prevent="$router.push(back)"
        >
          <template #icon><ArrowLeft class="size-4" /></template>
          {{ $t(returnToModels ? 'qr.backToModels' : 'qr.back') }}
        </Button>
        <h1 class="text-[26px] font-semibold leading-tight">
          {{
            $t(
              job?.purpose === 'preprint' && !isModelRun
                ? 'qr.preprint.runTitle'
                : 'qr.runTitle',
            )
          }}
        </h1>
      </div>
      <Button @click="reload">
<template #icon>
<RotateCw aria-hidden="true" class="size-4" />
</template>{{ $t('catalog.reload') }}
</Button>
    </div>
    <Alert v-if="error" :message="error" show-icon type="error" />
    <Spin v-else-if="loading && !job" />
    <template v-else-if="job">
      <Alert
        v-if="job.test_only"
        class="mb-4"
        :message="$t('qr.testOnly')"
        show-icon
        type="warning"
      />
      <Alert
        v-if="job.purpose === 'preprint' && !isModelRun"
        class="mb-4"
        :message="$t('qr.preprint.pending')"
        show-icon
        type="warning"
      />
      <Card class="mb-4">
        <div class="flex flex-wrap items-center gap-3">
          <Tag :color="colorForState[job.state]" class="m-0">
{{
            $t(
              job.purpose === 'preprint' && job.state === 'succeeded'
                ? 'qr.preprint.verified'
                : `qr.job.${ job.state}`,
            )
          }}
</Tag>
          <span>{{
            $t(isModelRun ? 'qr.modelProcessed' : 'qr.processed', {
              count: job.processed,
              total: job.total,
            })
          }}</span>
          <span class="text-sm text-muted-foreground">{{
            displayTime(job.created_at)
          }}</span>
        </div>
        <p
          v-if="job.last_error"
          :title="job.last_error"
          class="mt-3 text-sm text-destructive"
        >
          {{ errorMessage(job.last_error) }}
        </p>
        <Alert
          v-if="retryError"
          class="mt-3"
          :message="retryError"
          show-icon
          type="error"
        />
        <div
          v-if="canDownload && job.artifacts?.length"
          class="mt-4 flex flex-wrap items-center gap-3"
        >
          <Space wrap>
            <Button
              v-for="file in job.artifacts"
              :key="file.id"
              :href="qrApi.artifact(job.id, file.id)"
              :title="file.filename"
              rel="noopener"
              target="_blank"
              :type="file.id === 'qr-export.zip' ? 'primary' : 'default'"
            >
              <template #icon><Download class="size-4" /></template>
              {{ $t(artifactLabels[file.id]) }}
            </Button>
          </Space>
          <span v-if="job.expires_at" class="text-xs text-muted-foreground">
            {{
              $t('qr.downloadExpires', { time: displayTime(job.expires_at) })
            }}
          </span>
        </div>
        <p v-else-if="job.expired" class="mt-3 text-sm">
          {{ $t('qr.expired') }}
        </p>
        <p v-else-if="job.requires_regeneration" class="mt-3 text-sm">
          {{
            job.regeneration_reason
              ? errorMessage(job.regeneration_reason)
              : $t('qr.regenerationRequired')
          }}
        </p>
        <Button v-if="canRetry" class="mt-3" :loading="retrying" @click="retry">
<template #icon>
<RotateCw aria-hidden="true" class="size-4" />
</template>
          {{ $t('qr.retry') }}
        </Button>
      </Card>
      <section
        v-if="itemsKey"
        class="overflow-hidden rounded-lg border border-border bg-card"
      >
        <div class="flex flex-wrap gap-2 border-b border-border p-3">
          <Select
            v-model:value="decodeStatus"
            :aria-label="$t('qr.verification')"
            :options="decodeOptions"
            :placeholder="$t('qr.verification')"
            allow-clear
            class="w-36"
          />
          <Select
            v-model:value="sampleStatus"
            :aria-label="$t('qr.sample')"
            :options="sampleOptions"
            :placeholder="$t('qr.sample')"
            allow-clear
            class="w-44"
          />
        </div>
        <Alert
          v-if="items.error.value"
          class="m-3"
          :message="items.error.value"
          show-icon
          type="error"
        />
        <Table
          v-else
          :columns="columns"
          :data-source="items.data.value?.items ?? []"
          :loading="items.loading.value"
          :pagination="false"
          :scroll="{ x: isModelRun ? 1024 : 1169 }"
          :row-key="(record: QrItem) => record.qr_id ?? record.batch_id ?? ''"
          size="middle"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'identity'">
              <div>{{ record.model ?? '—' }}</div>
              <div v-if="record.color" class="text-xs text-muted-foreground">
                {{ record.color }}
              </div>
            </template>
            <template v-else-if="column.key === 'batch'">
              <span class="break-all">{{
                record.batch_code ?? record.batch_id
              }}</span>
              <div
                v-if="record.error && !sampleError(record)"
                class="break-all text-xs text-destructive"
              >
                {{ errorMessage(record.error) }}
              </div>
            </template>
            <template v-else-if="column.key === 'url'">
              <span
                class="line-clamp-2 break-all text-sm"
                :title="record.url"
                >{{ record.url ?? '—' }}</span>
            </template>
            <template
              v-else-if="
                column.key === 'png_status' ||
                column.key === 'svg_status' ||
                column.key === 'sample_status'
              "
            >
              <Tag
                v-if="checkStatus(record, column.key)"
                :color="
                  checkStatus(record, column.key) === 'passed'
                    ? 'success'
                    : checkStatus(record, column.key) === 'failed'
                      ? 'error'
                      : undefined
                "
                class="m-0"
              >
                {{ $t(`qr.check.${ checkStatus(record, column.key)}`) }}
              </Tag>
              <span v-else>—</span>
              <template v-if="column.key === 'sample_status'">
                <div
                  v-if="sampleError(record)"
                  :title="sampleError(record)"
                  class="mt-1 break-words text-xs text-destructive"
                >
                  {{ errorMessage(sampleError(record)) }}
                </div>
                <div
                  v-if="record.sample_verified_at || record.sample_http_status"
                  class="mt-1 flex flex-wrap gap-x-2 text-xs text-muted-foreground"
                >
                  <span v-if="record.sample_http_status">HTTP {{ record.sample_http_status }}</span>
                  <time
                    v-if="record.sample_verified_at"
                    :datetime="record.sample_verified_at"
                  >
                    {{ displayTime(record.sample_verified_at) }}
                  </time>
                </div>
              </template>
              <div
                v-else-if="
                  isModelRun &&
                  checkStatus(record, column.key) === 'failed' &&
                  record.error
                "
                class="mt-1 break-words text-xs text-destructive"
              >
                {{ errorMessage(record.error) }}
              </div>
            </template>
          </template>
        </Table>
        <CatalogPagination
          v-if="items.data.value"
          :current="page"
          :page-size="pageSize"
          :total="items.data.value.total"
          @change="
            (current, size) => {
              page = current;
              pageSize = size;
            }
          "
        />
      </section>
    </template>
  </StaffPage>
</template>
