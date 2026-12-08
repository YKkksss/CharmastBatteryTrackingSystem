<script lang="ts" setup>
import type { PublicationHistoryItem } from '#/api/core/batch-publication';

import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';

import { History, RotateCw, Undo2 } from '@vben/icons';

import {
  Alert,
  Button,
  Descriptions,
  DescriptionsItem,
  Empty,
  FormItem,
  Input,
  message,
  Modal,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { publicationApi } from '#/api/core/batch-publication';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import BatchReviewSnapshot from './batch-review-snapshot.vue';
import CatalogPagination from './catalog-pagination.vue';
import { displayTime, useCatalogLoad } from './catalog-state';

const props = defineProps<{ batchId: string; brandId: string }>();
const emit = defineEmits<{ changed: [] }>();
const { administrator } = useStaffPermissions();
const open = ref(false);
const page = ref(1);
const size = ref(20);
const pageKey = computed(() =>
  open.value
    ? ([props.brandId, props.batchId, page.value, size.value] as const)
    : undefined,
);
const history = useCatalogLoad(
  pageKey,
  ([brandId, batchId, current, pageSize], signal) =>
    publicationApi.history(brandId, batchId, current, pageSize, signal),
);
const selected = shallowRef<PublicationHistoryItem>();
const view = ref<'list' | 'preview' | 'rollback'>('list');
const note = ref('');
const working = ref(false);
const failure = ref('');
const expectedGeneration = ref<null | number>(null);
let controller: AbortController | undefined;
let requestKey: undefined | { data: string; key: string };
const detail = useCatalogLoad(
  computed(() =>
    open.value && selected.value
      ? ([props.brandId, props.batchId, selected.value.id] as const)
      : undefined,
  ),
  ([brandId, batchId, releaseId], signal) =>
    publicationApi.historyDetail(brandId, batchId, releaseId, signal),
);
const job = computed(() => history.data.value?.job);
const jobRunning = computed(() =>
  Boolean(
    job.value && ['activated', 'queued', 'running'].includes(job.value.state),
  ),
);
const canRetry = computed(
  () =>
    administrator.value &&
    job.value?.state === 'failed' &&
    !(history.data.value?.review_required && job.value.kind === 'emergency'),
);
const canRollback = computed(
  () =>
    administrator.value &&
    !jobRunning.value &&
    history.data.value?.active_generation != null,
);
const targetStillValid = computed(
  () =>
    canRollback.value &&
    !detail.error.value &&
    !detail.loading.value &&
    Boolean(detail.data.value) &&
    selected.value?.generation !== history.data.value?.active_generation &&
    expectedGeneration.value === history.data.value?.active_generation,
);
const title = computed(() =>
  $t(view.value === 'rollback' ? 'reviews.rollbackTitle' : 'reviews.history'),
);
const dismiss = useDialogDismiss({
  close() {
    if (view.value === 'list') open.value = false;
    resetSelection();
  },
  isBusy: () => working.value,
  isDirty: () => view.value === 'rollback' && Boolean(note.value.trim()),
});

function resetSelection() {
  selected.value = undefined;
  view.value = 'list';
  failure.value = '';
  note.value = '';
  requestKey = undefined;
  expectedGeneration.value = null;
}

function showHistory() {
  page.value = 1;
  resetSelection();
  open.value = true;
}

function select(
  record: PublicationHistoryItem,
  nextView: 'preview' | 'rollback',
) {
  resetSelection();
  selected.value = record;
  expectedGeneration.value = history.data.value?.active_generation ?? null;
  view.value = nextView;
}

onBeforeUnmount(() => controller?.abort());

watch(
  [open, job, history.loading, history.error],
  ([visible, progress, busy, problem], _, cleanup) => {
    if (!visible || !progress || busy || problem) return;
    if (!jobRunning.value) return;
    const timer = window.setTimeout(history.reload, 3000);
    cleanup(() => window.clearTimeout(timer));
  },
);

watch(
  () => history.data.value?.active_generation,
  (current, previous) => {
    if (current != null && previous != null && current !== previous)
      emit('changed');
  },
);

async function rollback() {
  const target = selected.value;
  const generation = expectedGeneration.value;
  const reason = note.value.trim();
  if (
    !target ||
    generation == null ||
    !reason ||
    !targetStillValid.value ||
    working.value
  )
    return;
  const data = JSON.stringify([target.id, generation, reason]);
  if (requestKey?.data !== data)
    requestKey = { data, key: crypto.randomUUID() };
  const request = new AbortController();
  controller = request;
  working.value = true;
  failure.value = '';
  try {
    await publicationApi.rollback(
      props.brandId,
      props.batchId,
      target.id,
      generation,
      reason,
      requestKey.key,
      request.signal,
    );
    if (request.signal.aborted) return;
    resetSelection();
    message.success($t('reviews.rollbackQueued'));
    history.reload();
    emit('changed');
  } catch (problem) {
    if (request.signal.aborted) return;
    failure.value = getApiMessage(problem, $t('catalog.loadFailed'));
    if ([409, 412].includes(getHttpStatus(problem) ?? 0)) history.reload();
  } finally {
    if (controller === request) working.value = false;
  }
}

async function retry() {
  const current = job.value;
  if (!current || !canRetry.value || working.value) return;
  const request = new AbortController();
  controller = request;
  working.value = true;
  failure.value = '';
  try {
    await publicationApi.retry(
      props.brandId,
      props.batchId,
      current.confirmation_id,
      request.signal,
    );
    if (request.signal.aborted) return;
    message.success($t('reviews.retryQueued'));
    history.reload();
    emit('changed');
  } catch (problem) {
    if (request.signal.aborted) return;
    failure.value = getApiMessage(problem, $t('publication.retryFailed'));
    if (getHttpStatus(problem) === 409) history.reload();
  } finally {
    if (controller === request) working.value = false;
  }
}
</script>

<template>
  <Button @click="showHistory">
    <template #icon><History aria-hidden="true" class="size-4" /></template>
    {{ $t('reviews.history') }}
  </Button>
  <Modal
    :open="open"
    :title="title"
    :width="
      view === 'rollback'
        ? 'min(680px, calc(100vw - 32px))'
        : 'min(1020px, calc(100vw - 32px))'
    "
    :body-style="{ maxHeight: '70dvh', overflowY: 'auto' }"
    :closable="!working"
    :keyboard="!working"
    :mask-closable="!working"
    centered
    @cancel="dismiss"
  >
    <div class="grid gap-4 py-1">
      <Alert
        v-if="history.error.value || failure"
        :message="history.error.value || failure"
        show-icon
        type="error"
      />
      <template v-if="view === 'list'">
        <div v-if="history.data.value?.public_url" class="break-all text-sm">
          <span class="mr-2 text-muted-foreground">{{
            $t('catalog.route')
          }}</span>
          <a
            :href="history.data.value.public_url"
            class="text-primary hover:underline"
            target="_blank"
            rel="noopener noreferrer"
            >{{ history.data.value.public_url }}</a
          >
        </div>
        <Alert
          v-if="job"
          :message="$t(`publication.buildState.${job.state}`)"
          :description="job.last_error || undefined"
          :type="job.state === 'failed' ? 'error' : 'info'"
          show-icon
        >
          <template v-if="canRetry" #action>
            <Button size="small" :loading="working" @click="retry">
              <template #icon
                ><RotateCw aria-hidden="true" class="size-4"
              /></template>
              {{ $t('publication.retryBuild') }}
            </Button>
          </template>
        </Alert>
        <div class="overflow-hidden rounded-md border border-border">
          <Table
            :data-source="history.data.value?.items ?? []"
            :pagination="false"
            :loading="history.loading.value"
            :scroll="{ x: 680 }"
            row-key="id"
            size="small"
          >
            <template #emptyText
              ><Empty :description="$t('reviews.noHistory')"
            /></template>
            <Table.Column key="version" :title="$t('reviews.version')">
              <template #default="{ record }"
                >{{
                  $t('reviews.generation', { generation: record.generation })
                }}
                <div class="text-xs text-muted-foreground">
                  {{ `V${record.draft_version}` }}
                </div></template
              >
            </Table.Column>
            <Table.Column key="state" :title="$t('reviews.publicationStatus')">
              <template #default="{ record }"
                ><Tag :color="record.active ? 'green' : undefined">{{
                  $t(record.active ? 'reviews.active' : 'reviews.inactive')
                }}</Tag></template
              >
            </Table.Column>
            <Table.Column key="kind" :title="$t('reviews.kind')">
              <template #default="{ record }">{{
                $t(`reviews.${record.kind}`)
              }}</template>
            </Table.Column>
            <Table.Column key="actor" :title="$t('reviews.actor')">
              <template #default="{ record }">{{
                record.actor_name || '—'
              }}</template>
            </Table.Column>
            <Table.Column key="verified" :title="$t('reviews.verifiedAt')">
              <template #default="{ record }">{{
                displayTime(record.verified_at)
              }}</template>
            </Table.Column>
            <Table.Column key="actions" :title="$t('reviews.actions')">
              <template #default="{ record }">
                <Button
                  type="link"
                  size="small"
                  @click="select(record, 'preview')"
                  >{{ $t('catalog.view') }}</Button
                >
                <Button
                  v-if="administrator && !record.active"
                  type="link"
                  size="small"
                  :disabled="!canRollback"
                  @click="select(record, 'rollback')"
                  >{{ $t('reviews.rollback') }}</Button
                >
              </template>
            </Table.Column>
          </Table>
          <CatalogPagination
            :current="page"
            :page-size="size"
            :total="history.data.value?.total ?? 0"
            @change="
              (nextPage, nextSize) => {
                page = nextPage;
                size = nextSize;
              }
            "
          />
        </div>
      </template>
      <template v-else>
        <Alert
          v-if="detail.error.value"
          :message="detail.error.value"
          show-icon
          type="error"
        />
        <Skeleton v-else-if="detail.loading.value" active />
        <template v-else-if="detail.data.value">
          <Descriptions :column="2" layout="vertical" size="small">
            <DescriptionsItem :label="$t('reviews.targetVersion')">{{
              $t('reviews.generation', {
                generation: detail.data.value.release.generation,
              })
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('reviews.verifiedAt')">{{
              displayTime(detail.data.value.release.verified_at)
            }}</DescriptionsItem>
            <DescriptionsItem
              v-if="detail.data.value.release.reason"
              :span="2"
              :label="$t('reviews.decisionReason')"
              >{{ detail.data.value.release.reason }}</DescriptionsItem
            >
            <DescriptionsItem
              v-if="view === 'rollback'"
              :label="$t('reviews.activeVersion')"
              >{{
                $t('reviews.generation', {
                  generation: history.data.value?.active_generation,
                })
              }}</DescriptionsItem
            >
            <DescriptionsItem
              v-if="view === 'rollback'"
              :label="$t('catalog.route')"
              ><span class="break-all">{{
                history.data.value?.public_url
              }}</span></DescriptionsItem
            >
          </Descriptions>
          <BatchReviewSnapshot
            v-if="view === 'preview'"
            :snapshot="detail.data.value.snapshot"
          />
          <template v-else>
            <Alert
              :message="$t('reviews.rollbackHint')"
              show-icon
              type="warning"
            />
            <FormItem
              :label="$t('reviews.rollbackReason')"
              html-for="batch-rollback-reason"
              required
              class="!mb-0"
            >
              <Input.TextArea
                id="batch-rollback-reason"
                v-model:value="note"
                :rows="3"
                :maxlength="500"
                :disabled="working"
              />
            </FormItem>
          </template>
        </template>
      </template>
    </div>
    <template #footer>
      <Button :disabled="working" @click="dismiss">{{
        $t(view === 'list' ? 'reviews.close' : 'catalog.cancel')
      }}</Button>
      <Button
        v-if="view === 'list'"
        :loading="history.loading.value"
        @click="history.reload"
      >
        <template #icon><RotateCw aria-hidden="true" class="size-4" /></template
        >{{ $t('catalog.reload') }}
      </Button>
      <Button
        v-if="view === 'rollback'"
        danger
        type="primary"
        :loading="working"
        :disabled="!targetStillValid || !note.trim()"
        @click="rollback"
      >
        <template #icon><Undo2 aria-hidden="true" class="size-4" /></template
        >{{ $t('reviews.rollback') }}
      </Button>
    </template>
  </Modal>
</template>
