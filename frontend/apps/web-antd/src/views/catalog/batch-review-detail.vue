<script lang="ts" setup>
import type { BatchReviewDecision } from '#/api/core/batch-reviews';

import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute } from 'vue-router';

import { ArrowLeft, Check, RotateCw, Undo2 } from '@vben/icons';

import {
  Alert,
  Button,
  Card,
  Descriptions,
  DescriptionsItem,
  FormItem,
  Input,
  message,
  Modal,
  Skeleton,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { batchReviewApi } from '#/api/core/batch-reviews';
import { getApiMessage, getHttpStatus } from '#/api/request';
import StaffPage from '#/components/staff-page.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { snapshotDiff } from './batch-review-diff';
import BatchReviewSnapshot from './batch-review-snapshot.vue';
import BatchReviewStatusTag from './batch-review-status.vue';
import { displayTime, paramText, useCatalogLoad } from './catalog-state';

const route = useRoute();
const { administrator, allowsPage } = useStaffPermissions();
const reviewId = computed(() => paramText(route.params.reviewId) || undefined);
const {
  data: review,
  error,
  loading,
  reload,
} = useCatalogLoad(reviewId, batchReviewApi.detail);
const differences = computed(() =>
  review.value
    ? snapshotDiff(review.value.current, review.value.submitted)
    : [],
);
const previewTab = ref('differences');
const decision = ref<BatchReviewDecision>();
const note = ref('');
const saving = ref(false);
const failure = ref('');
const actionError = ref('');
const draftVersion = computed(() => review.value?.submitted.draft_version);
const canDecide = computed(
  () =>
    administrator.value &&
    review.value?.status === 'pending' &&
    review.value.can_decide,
);
const decisionKey = computed(() =>
  decision.value === 'return' ? 'return' : 'approve',
);
const decisionBlocker = computed(() => {
  switch (review.value?.decision_blocker) {
    case 'self_review': {
      return 'reviews.selfReview';
    }
    case 'workflow_disabled': {
      return 'reviews.workflowDisabled';
    }
    default: {
      return 'reviews.cannotDecide';
    }
  }
});
const latestJob = computed(() => {
  const job = review.value?.publication?.job;
  return job && job.confirmation_id === review.value?.confirmation_id
    ? job
    : undefined;
});
let controller: AbortController | undefined;

function resetDecision() {
  decision.value = undefined;
  note.value = '';
  actionError.value = '';
}

const dismiss = useDialogDismiss({
  close: resetDecision,
  isBusy: () => saving.value,
  isDirty: () => Boolean(note.value.trim()),
});

watch(reviewId, () => {
  controller?.abort();
  saving.value = false;
  previewTab.value = 'differences';
  failure.value = '';
  resetDecision();
});
onBeforeUnmount(() => controller?.abort());

watch(
  [latestJob, loading, error, reviewId],
  ([job, busy, problem, id], _, cleanup) => {
    if (
      !id ||
      problem ||
      busy ||
      !job ||
      !['activated', 'queued', 'running'].includes(job.state)
    )
      return;
    const timer = window.setTimeout(reload, 3000);
    cleanup(() => window.clearTimeout(timer));
  },
);

function openDecision(value: BatchReviewDecision) {
  if (!canDecide.value) return;
  resetDecision();
  decision.value = value;
}

async function saveDecision() {
  const action = decision.value;
  const id = reviewId.value;
  const reason = note.value.trim();
  if (
    !action ||
    !id ||
    !review.value ||
    !canDecide.value ||
    saving.value ||
    (action === 'return' && !reason)
  )
    return;
  const request = new AbortController();
  controller?.abort();
  controller = request;
  saving.value = true;
  actionError.value = '';
  failure.value = '';
  try {
    await batchReviewApi.decide(
      id,
      action,
      reason,
      review.value.publication?.active?.confirmation_id ?? null,
      request.signal,
    );
    if (request.signal.aborted || reviewId.value !== id) return;
    resetDecision();
    message.success(
      $t(action === 'return' ? 'reviews.returned' : 'reviews.approved'),
    );
    reload();
  } catch (problem) {
    if (request.signal.aborted || reviewId.value !== id) return;
    const explanation = getApiMessage(problem, $t('catalog.loadFailed'));
    if ([403, 409, 412].includes(getHttpStatus(problem) ?? 0)) {
      resetDecision();
      failure.value = explanation;
      reload();
    } else {
      actionError.value = explanation;
    }
  } finally {
    if (controller === request) saving.value = false;
  }
}
</script>

<template>
  <StaffPage>
    <RouterLink
      :to="{ name: 'BatchReviews', query: route.query }"
      class="mb-3 inline-flex items-center gap-1.5 text-sm text-primary hover:underline"
    >
      <ArrowLeft aria-hidden="true" class="size-4" />{{ $t('reviews.back') }}
    </RouterLink>
    <header class="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="mb-1 text-2xl font-semibold">{{ $t('reviews.detail') }}</h1>
        <p v-if="review" class="m-0 text-sm text-muted-foreground">
          {{
            [
              review.identity.brand_name,
              review.identity.model,
              review.identity.color,
              review.identity.batch_code,
            ]
              .filter(Boolean)
              .join(' · ')
          }}
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <Button :loading="loading" @click="reload">
          <template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}
        </Button>
        <template v-if="canDecide">
          <Button @click="openDecision('return')">
            <template #icon
              ><Undo2 aria-hidden="true" class="size-4" /></template
            >{{ $t('reviews.return') }}
          </Button>
          <Button type="primary" @click="openDecision('approve')">
            <template #icon
              ><Check aria-hidden="true" class="size-4" /></template
            >{{ $t('reviews.approve') }}
          </Button>
        </template>
      </div>
    </header>
    <Alert
      v-if="error || failure"
      class="mb-4"
      :message="error || failure"
      type="error"
      show-icon
    />
    <Skeleton v-if="loading && !review" active />
    <template v-if="review">
      <Alert
        v-if="administrator && review.status === 'pending' && !canDecide"
        class="mb-4"
        :message="$t(decisionBlocker)"
        type="info"
        show-icon
      />
      <Card class="mb-4" size="small">
        <Descriptions
          size="small"
          :column="{ xs: 1, sm: 2, xl: 4 }"
          layout="vertical"
        >
          <DescriptionsItem :label="$t('reviews.reviewStatus')"
            ><BatchReviewStatusTag :review="review"
          /></DescriptionsItem>
          <DescriptionsItem :label="$t('reviews.publicationStatus')"
            ><BatchReviewStatusTag :review="review" publication
          /></DescriptionsItem>
          <DescriptionsItem :label="$t('reviews.submittedBy')">{{
            review.submitted_name
          }}</DescriptionsItem>
          <DescriptionsItem :label="$t('reviews.submittedAt')">{{
            displayTime(review.submitted_at)
          }}</DescriptionsItem>
          <DescriptionsItem :label="$t('catalog.draftVersion')">{{
            `V${draftVersion}`
          }}</DescriptionsItem>
          <DescriptionsItem :label="$t('reviews.participants')">
            <Tag
              v-for="participant in review.participants"
              :key="participant.id"
              class="mb-1"
              >{{ participant.display_name }}</Tag
            >
          </DescriptionsItem>
          <template v-if="review.decided_at">
            <DescriptionsItem :label="$t('reviews.decidedBy')">{{
              review.decided_name || '—'
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('reviews.decidedAt')">{{
              displayTime(review.decided_at)
            }}</DescriptionsItem>
          </template>
          <DescriptionsItem
            v-if="review.decision_reason"
            :span="2"
            :label="$t('reviews.decisionReason')"
          >
            <span class="whitespace-pre-wrap break-words">{{
              review.decision_reason
            }}</span>
          </DescriptionsItem>
          <DescriptionsItem
            v-if="latestJob?.last_error"
            :span="2"
            :label="$t('reviews.failedReason')"
          >
            <span class="break-words text-destructive">{{
              latestJob.last_error
            }}</span>
          </DescriptionsItem>
        </Descriptions>
        <RouterLink
          v-if="allowsPage('page.batches')"
          :to="{
            name: 'CatalogBatch',
            params: { brandKey: review.brand_id, batchId: review.batch_id },
          }"
          class="text-primary hover:underline"
          >{{ $t('catalog.batchDetail') }}</RouterLink
        >
      </Card>
      <Card size="small">
        <Tabs v-model:active-key="previewTab">
          <TabPane key="differences" :tab="$t('reviews.differences')">
            <p v-if="!review.current" class="text-sm text-muted-foreground">
              {{ $t('reviews.noPublicVersion') }}
            </p>
            <div v-if="differences.length" class="overflow-x-auto">
              <table
                class="w-full min-w-[600px] border-collapse text-left text-sm"
              >
                <thead class="bg-muted/50">
                  <tr>
                    <th class="w-1/4 px-3 py-3 font-medium" scope="col">
                      {{ $t('reviews.field') }}
                    </th>
                    <th class="px-3 py-3 font-medium" scope="col">
                      {{ $t('reviews.current') }}
                    </th>
                    <th class="px-3 py-3 font-medium" scope="col">
                      {{ $t('reviews.frozen') }}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="change in differences"
                    :key="change.key"
                    class="border-b border-border last:border-0"
                  >
                    <th scope="row" class="px-3 py-3 text-left font-normal">
                      <span class="block text-xs text-muted-foreground">{{
                        change.group
                      }}</span>
                      <span
                        v-if="
                          change.oldLabel && change.label !== change.oldLabel
                        "
                        class="mr-1 text-muted-foreground line-through"
                        >{{ change.oldLabel }}</span
                      >
                      {{ change.label }}
                    </th>
                    <td
                      class="w-[37.5%] whitespace-pre-wrap break-all px-3 py-3 align-top text-muted-foreground"
                    >
                      {{ change.before || '—' }}
                    </td>
                    <td
                      class="w-[37.5%] whitespace-pre-wrap break-all px-3 py-3 align-top"
                    >
                      {{ change.after || '—' }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-else class="m-0 text-sm text-muted-foreground">
              {{ $t('reviews.noDifferences') }}
            </p>
          </TabPane>
          <TabPane key="snapshot" :tab="$t('reviews.showFrozen')">
            <BatchReviewSnapshot :snapshot="review.submitted" />
          </TabPane>
        </Tabs>
      </Card>
    </template>
    <Modal
      :open="Boolean(decision)"
      :title="$t(`reviews.${decisionKey}`)"
      :cancel-text="$t('catalog.cancel')"
      :ok-text="$t(`reviews.${decisionKey}`)"
      :ok-button-props="{
        disabled: !canDecide || (decision === 'return' && !note.trim()),
      }"
      :closable="!saving"
      :keyboard="!saving"
      :mask-closable="!saving"
      :confirm-loading="saving"
      centered
      @cancel="dismiss"
      @ok="saveDecision"
    >
      <div class="grid gap-4 pt-2">
        <Alert
          :message="$t(`reviews.${decisionKey}Hint`)"
          type="info"
          show-icon
        />
        <FormItem
          :label="
            $t(
              decision === 'return'
                ? 'reviews.returnReason'
                : 'reviews.approveReason',
            )
          "
          :required="decision === 'return'"
          html-for="batch-review-note"
          class="!mb-0"
        >
          <Input.TextArea
            id="batch-review-note"
            v-model:value="note"
            :rows="3"
            :maxlength="500"
            :disabled="saving"
          />
        </FormItem>
        <Alert
          v-if="actionError"
          :message="actionError"
          type="error"
          show-icon
        />
      </div>
    </Modal>
  </StaffPage>
</template>
