<script lang="ts" setup>
import type { BatchReviewDecision } from '#/api/core/batch-reviews';
import type { ModelQrReview } from '#/api/core/model-qr-reviews';

import { computed, ref, watch } from 'vue';

import {
  Alert,
  Button,
  FormItem,
  Input,
  message,
  Modal,
  Select,
  Skeleton,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { modelQrReviewApi } from '#/api/core/model-qr-reviews';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { displayTime, useCatalogLoad } from './catalog-state';
import { modelQrComparisonLanguageOptions } from './content-languages';
import ModelQrChangeList from './model-qr-change-list.vue';
import ScanTranslationReviewStatus from './scan-translation-review-status.vue';

const props = defineProps<{ listedStatus: ModelQrReview['status']; reviewId: string }>();
const emit = defineEmits<{ close: []; updated: [] }>();
const {
  data: review,
  error,
  loading,
  reload,
} = useCatalogLoad(
  computed(() => props.reviewId),
  modelQrReviewApi.detail,
);
const note = ref('');
const canDecide = computed(() => review.value?.status === 'pending' && review.value.can_decide);
watch(() => review.value?.status, (status) => {
  if (status !== 'cancelled') return;
  note.value = '';
  if (props.listedStatus === 'pending') emit('updated');
});
const saving = ref<BatchReviewDecision>();
const actionError = ref('');
const issue = computed(() => actionError.value || error.value);
const publicationInProgress = computed(
  () =>
    review.value?.publication_status === 'publishing' ||
    review.value?.publication_status === 'withdrawing',
);
const previewLocale = ref<string>();
const activeReviewTab = ref('changes');
const previewLanguageOptions = computed(() => {
  const record = review.value;
  return modelQrComparisonLanguageOptions(
    record?.review_kind === 'content'
      ? record.comparison.language_changes
      : [],
  );
});
const localizedPreview = useCatalogLoad(
  computed(() => previewLocale.value
    ? { locale: previewLocale.value, id: props.reviewId }
    : undefined),
  ({ id, locale }, signal) => modelQrReviewApi.detail(id, signal, locale),
);
const comparison = computed(() => {
  const localized = localizedPreview.data.value;
  if (localized?.review_kind === 'content') return localized.comparison;
  return review.value?.review_kind === 'content' ? review.value.comparison : undefined;
});
const dismiss = useDialogDismiss({
  close: () => emit('close'),
  isBusy: () => Boolean(saving.value),
  isDirty: () => Boolean(note.value.trim()),
});

watch(
  [publicationInProgress, loading, error],
  ([publishing, busy, failure], previous, cleanup) => {
    if (!publishing && previous[0]) emit('updated');
    if (!publishing || busy || failure) return;
    const timer = window.setTimeout(reload, 3000);
    cleanup(() => window.clearTimeout(timer));
  },
);

async function decide(decision: BatchReviewDecision) {
  const record = review.value;
  const reason = note.value.trim();
  if (
    loading.value ||
    saving.value ||
    !record ||
    !canDecide.value ||
    (decision === 'return' && !reason)
  )
    return;
  saving.value = decision;
  actionError.value = '';
  try {
    await modelQrReviewApi.decide(record, decision, reason);
    note.value = '';
    message.success(
      $t(decision === 'return' ? 'reviews.returned' : 'reviews.approved'),
    );
    emit('updated');
    reload();
  } catch (cause) {
    actionError.value = getApiMessage(cause, $t('catalog.saveFailed'));
    if ([403, 404, 409, 412].includes(getHttpStatus(cause) ?? 0)) {
      emit('updated');
      reload();
    }
  } finally {
    saving.value = undefined;
  }
}
</script>

<template>
  <Modal
    :open="true"
    :title="$t('reviews.modelQrDetail')"
    width="min(96vw, 1240px)"
    :closable="!saving"
    :keyboard="!saving"
    :mask-closable="false"
    @cancel="dismiss"
  >
    <div class="max-h-[75vh] space-y-4 overflow-y-auto px-1 py-3">
      <Alert v-if="issue" :message="issue" show-icon type="error">
        <template v-if="error" #action>
          <Button size="small" @click="reload">
{{
            $t('catalog.reload')
          }}
</Button>
        </template>
      </Alert>
      <Skeleton v-if="loading && !review" active />
      <template v-if="review">
        <dl
          class="m-0 grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 gap-y-2"
        >
          <dt>{{ $t('catalog.brandModel') }}</dt>
          <dd class="m-0 break-all">{{ review.brand_name }} · {{ review.model_name }} · {{ review.qr_name }}</dd>
          <dt>{{ $t('model-qr.address') }}</dt>
          <dd class="m-0 break-all">{{ review.url }}</dd>
          <dt>{{ $t('reviews.kind') }}</dt>
          <dd class="m-0">
            {{ $t(`reviews.modelQrOperation.${review.review_kind}`) }}
          </dd>
          <dt>{{ $t('reviews.reviewStatus') }}</dt>
          <dd class="m-0">
            <Tag
              :color="{ pending: 'processing', approved: 'success', returned: 'warning', cancelled: 'default' }[review.status]"
            >
              {{ $t(`reviews.${review.status}`) }}
            </Tag>
            <span v-if="review.publication_status">{{
              $t(`reviews.${review.publication_status}`)
            }}</span>
          </dd>
          <dt>{{ $t('reviews.submittedBy') }}</dt>
          <dd class="m-0">
            {{ review.submitted_name }} · {{ displayTime(review.submitted_at) }}
          </dd>
          <template v-if="review.decided_at">
            <dt>{{ $t(review.status === 'cancelled' ? 'reviews.cancelledBy' : 'reviews.decidedBy') }}</dt>
            <dd class="m-0">
              {{ review.decided_name }} · {{ displayTime(review.decided_at) }}
            </dd>
          </template>
          <template v-if="review.reason">
            <dt>{{ $t('reviews.decisionReason') }}</dt>
            <dd class="m-0 whitespace-pre-wrap break-words">
              {{ review.reason }}
            </dd>
          </template>
          <template v-if="review.request_reason">
            <dt>{{ $t('reviews.withdrawalReason') }}</dt>
            <dd class="m-0 whitespace-pre-wrap break-words">
              {{ review.request_reason }}
            </dd>
          </template>
          <template
            v-if="
              review.review_kind === 'withdrawal' &&
              review.protection_reasons.length
            "
          >
            <dt>{{ $t('reviews.withdrawalProtectionTitle') }}</dt>
            <dd class="m-0">
              <Tag v-for="item in review.protection_reasons" :key="item">
                {{ $t(`reviews.withdrawalProtection.${item}`) }}
              </Tag>
            </dd>
          </template>
        </dl>
        <Alert
          v-if="review.publication_error"
          :message="review.publication_error"
          show-icon
          type="error"
        />
        <template v-if="review.review_kind === 'content'">
          <ScanTranslationReviewStatus
            :progress="review.comparison.translation_progress"
          />
          <div v-if="previewLanguageOptions.length">
            <Select
              :value="previewLocale ?? review.comparison.locale"
              :aria-label="$t('scan-translations.previewLanguage')"
              :options="previewLanguageOptions"
              class="mb-3 w-64 max-w-full"
              @update:value="previewLocale = typeof $event === 'string' && $event !== review.comparison.locale ? $event : undefined"
            />
            <Alert
              v-if="localizedPreview.error.value"
              :message="localizedPreview.error.value"
              class="mb-3"
              type="error"
              show-icon
            >
              <template #action>
                <Button size="small" @click="localizedPreview.reload">
                  {{ $t('catalog.reload') }}
                </Button>
              </template>
            </Alert>
          </div>
          <Skeleton v-if="localizedPreview.loading.value" active />
          <Tabs
            v-else-if="comparison && !localizedPreview.error.value"
            v-model:active-key="activeReviewTab"
          >
            <TabPane key="changes" :tab="$t('reviews.differences')">
              <ModelQrChangeList :changes="comparison.changes" />
            </TabPane>
            <TabPane key="preview" :tab="$t('scan-template.compareRelease')">
              <div class="grid gap-3 sm:grid-cols-2">
                <section class="min-w-0">
                  <h3>
                    {{ $t('reviews.baselineRelease') }}
                    <template v-if="comparison.current_version">
                      · V{{ comparison.current_version }}
                    </template>
                  </h3>
                  <iframe
                    v-if="comparison.current_html"
                    :srcdoc="comparison.current_html"
                    :title="$t('reviews.baselineRelease')"
                    sandbox="allow-same-origin"
                    class="h-[52vh] w-full rounded border border-border"
                  ></iframe>
                  <p v-else>
                    {{ $t(comparison.current_version === null ? 'scan-template.noRelease' : 'model-qr.languageUnavailable') }}
                  </p>
                </section>
                <section class="min-w-0">
                  <h3>
                    {{ $t('scan-template.reviewRelease') }} · V{{
                      comparison.proposed_version
                    }}
                  </h3>
                  <iframe
                    v-if="comparison.proposed_html"
                    :srcdoc="comparison.proposed_html"
                    :title="$t('scan-template.reviewRelease')"
                    sandbox="allow-same-origin"
                    class="h-[52vh] w-full rounded border border-border"
                  ></iframe>
                  <p v-else>{{ $t('model-qr.languageUnavailable') }}</p>
                </section>
              </div>
            </TabPane>
          </Tabs>
        </template>
        <template v-else>
          <Alert
            v-if="review.status === 'pending'"
            :message="$t('reviews.withdrawalHint')"
            show-icon
            type="warning"
          />
          <iframe
            v-if="review.current_html"
            :srcdoc="review.current_html"
            :title="$t('reviews.baselineRelease')"
            sandbox="allow-same-origin"
            class="h-[42vh] w-full rounded border border-border"
          ></iframe>
        </template>
        <FormItem
          v-if="canDecide"
          class="!mb-0"
          :label="$t('reviews.templateDecisionReason')"
        >
          <Input.TextArea
            v-model:value="note"
            :aria-label="$t('reviews.templateDecisionReason')"
            :disabled="Boolean(saving)"
            :maxlength="500"
            :rows="2"
          />
        </FormItem>
      </template>
    </div>
    <template #footer>
      <Button :disabled="Boolean(saving)" @click="dismiss">
        {{ $t('reviews.close') }}
      </Button>
      <template v-if="review && canDecide">
        <Button
          :disabled="loading || Boolean(saving) || !note.trim()"
          :loading="saving === 'return'"
          @click="decide('return')"
        >
          {{ $t('reviews.return') }}
        </Button>
        <Button
          :danger="review.review_kind === 'withdrawal'"
          :disabled="loading || Boolean(saving)"
          :loading="saving === 'approve'"
          type="primary"
          @click="decide('approve')"
        >
          {{
            $t(
              review.review_kind === 'withdrawal'
                ? 'reviews.approveWithdrawal'
                : 'reviews.approve',
            )
          }}
        </Button>
      </template>
    </template>
  </Modal>
</template>
