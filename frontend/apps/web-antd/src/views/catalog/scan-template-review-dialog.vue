<script lang="ts" setup>
import type { BatchReviewDecision } from '#/api/core/batch-reviews';
import type { ScanTemplateReview } from '#/api/core/scan-template-reviews';

import { computed, ref } from 'vue';

import { Alert, Button, Input, message, Modal } from 'ant-design-vue';

import { scanTemplateReviewApi } from '#/api/core/scan-template-reviews';
import { getApiMessage } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import BrandPageTemplatePreview from '#/views/dashboard/workspace/brand-page-template-preview.vue';

import { displayTime, useCatalogLoad } from './catalog-state';
import ScanTemplateImpact from './scan-template-impact.vue';
import ScanTemplateReviewComparison from './scan-template-review-comparison.vue';
import ScanTranslationReviewStatus from './scan-translation-review-status.vue';

const props = defineProps<{ review: ScanTemplateReview }>();
const emit = defineEmits<{ close: []; updated: [] }>();
const { allowsPage } = useStaffPermissions();
const templateName = computed(() =>
  props.review.is_default
    ? $t('scan-template.defaultTemplate')
    : props.review.template_name,
);
const preview = ref(false);
const reason = ref('');
const saving = ref<BatchReviewDecision>();
const error = ref('');
const details = useCatalogLoad(
  computed(() => props.review.id),
  scanTemplateReviewApi.comparison,
);
const impactUnavailable = computed(
  () =>
    details.loading.value ||
    Boolean(details.error.value) ||
    !details.data.value,
);

function close() {
  if (!saving.value) emit('close');
}

async function decide(decision: BatchReviewDecision) {
  if (saving.value || !props.review.can_decide || impactUnavailable.value)
    return;
  saving.value = decision;
  error.value = '';
  try {
    await scanTemplateReviewApi.decide(
      props.review,
      decision,
      reason.value.trim(),
    );
    message.success($t('scan-template.decisionSaved'));
    emit('updated');
    emit('close');
  } catch (cause) {
    error.value = getApiMessage(cause, $t('catalog.loadFailed'));
    emit('updated');
  } finally {
    saving.value = undefined;
  }
}
</script>

<template>
  <Modal
    :open="!preview"
    :title="$t('reviews.templateDetail')"
    width="min(96vw, 1160px)"
    :closable="!saving"
    :mask-closable="false"
    @cancel="close"
  >
    <div class="max-h-[75vh] space-y-4 overflow-y-auto px-1 py-3">
      <dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
        <dt>{{ $t('catalog.brand') }}</dt>
        <dd class="m-0">{{ review.brand_name }}</dd>
        <dt>{{ $t('reviews.templateName') }}</dt>
        <dd class="m-0 break-all">
          {{ templateName
          }}<template v-if="review.revision_number">
            · V{{ review.revision_number }}
          </template>
        </dd>
        <dt>{{ $t('reviews.kind') }}</dt>
        <dd class="m-0">
          {{
            $t(
              `reviews.templateOperation.${review.activate_on_approval ? 'contentAndActivate' : review.operation}`,
            )
          }}
        </dd>
        <dt>{{ $t('reviews.reviewStatus') }}</dt>
        <dd class="m-0">{{ $t(`reviews.${review.status}`) }}</dd>
        <dt>{{ $t('reviews.submittedBy') }}</dt>
        <dd class="m-0">
          {{ review.submitted_by_name }} ·
          {{ displayTime(review.submitted_at) }}
        </dd>
        <template v-if="review.decided_at">
          <dt>{{ $t('reviews.decidedBy') }}</dt>
          <dd class="m-0">
            {{ review.decided_by_name }} · {{ displayTime(review.decided_at) }}
          </dd>
        </template>
        <template v-if="review.reason">
          <dt>{{ $t('reviews.decisionReason') }}</dt>
          <dd class="m-0 break-all">{{ review.reason }}</dd>
        </template>
      </dl>
      <Alert
        v-if="review.status === 'pending' && !review.can_decide"
        :message="$t('reviews.cannotDecide')"
        type="info"
        show-icon
      />
      <ScanTemplateImpact
        :loading="details.loading.value"
        :error="details.error.value"
        :result="details.data.value"
        @reload="details.reload"
      />
      <template v-if="details.data.value">
        <ScanTemplateReviewComparison
          :review-id="review.id"
          :comparison="details.data.value"
        />
        <ScanTranslationReviewStatus
          :progress="details.data.value.translation_progress"
        />
      </template>
      <Button
        v-if="
          allowsPage('page.brands') && (review.revision_id || review.is_default)
        "
        class="mb-3"
        @click="preview = true"
      >
        {{ $t('reviews.showFrozen') }}
      </Button>
      <Input.TextArea
        v-if="review.can_decide"
        v-model:value="reason"
        :aria-label="$t('reviews.templateDecisionReason')"
        :disabled="Boolean(saving)"
        :maxlength="500"
        :placeholder="$t('reviews.templateDecisionReason')"
        :rows="3"
      />
      <Alert
        v-if="error"
        class="mt-3"
        :message="error"
        show-icon
        type="error"
      />
    </div>
    <template #footer>
      <Button :disabled="Boolean(saving)" @click="close">
        {{ $t('reviews.close') }}
      </Button>
      <template v-if="review.can_decide">
        <Button
          :disabled="impactUnavailable || !reason.trim() || Boolean(saving)"
          :loading="saving === 'return'"
          @click="decide('return')"
        >
          {{ $t('reviews.return') }}
        </Button>
        <Button
          type="primary"
          :disabled="impactUnavailable || Boolean(saving)"
          :loading="saving === 'approve'"
          @click="decide('approve')"
        >
          {{ $t('scan-template.approve') }}
        </Button>
      </template>
    </template>
  </Modal>
  <BrandPageTemplatePreview
    v-if="preview"
    :brand-id="review.brand_id"
    :selected="
      review.revision_id
        ? { label: templateName, revisionId: review.revision_id }
        : { label: templateName, layout: {} }
    "
    @close="preview = false"
  />
</template>
