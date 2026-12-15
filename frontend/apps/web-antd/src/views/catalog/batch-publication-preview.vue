<script lang="ts" setup>
import type { PublicationBlocker } from '#/api/core/batch-publication';

import {
  computed,
  h,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  ref,
  watch,
} from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { ArrowLeft, Play, RotateCw, SquareCheckBig, X } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import {
  Alert,
  Button,
  Card,
  Checkbox,
  Descriptions,
  DescriptionsItem,
  Form,
  FormItem,
  Input,
  message,
  Modal,
  Skeleton,
  Tag,
} from 'ant-design-vue';

import { publicationApi } from '#/api/core/batch-publication';
import { batchReviewApi } from '#/api/core/batch-reviews';
import { brandLogoUrl } from '#/api/core/brands';
import { attachmentContentUrl } from '#/api/core/files';
import { getApiMessage, getHttpStatus } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { snapshotSummary } from './batch-review-diff';
import BatchReviewStatusTag from './batch-review-status.vue';
import CatalogPage from './catalog-page.vue';
import {
  displayTime,
  paramText,
  useCatalogBrand,
  useCatalogLoad,
} from './catalog-state';

const route = useRoute();
const router = useRouter();
const user = useUserStore();
const workspace = useCatalogBrand('CatalogBatches');
const { brand, brandError, brandLoading, brandOptions } = workspace;
const id = computed(() => paramText(route.params.batchId));
const target = computed(() =>
  brand.value && id.value ? ([brand.value.id, id.value] as const) : undefined,
);
const {
  data: preview,
  error,
  loading,
  reload,
} = useCatalogLoad(target, ([brandId, batchId], signal) =>
  publicationApi.preview(brandId, batchId, signal),
);
const summary = computed(() => preview.value ? snapshotSummary(preview.value) : {});
const isAdmin = computed(
  () => user.userInfo?.roles?.includes('admin') === true,
);
const { allows, allowsPage } = useStaffPermissions();
const formalReview = computed(() => preview.value?.review_required === true);
const latestReview = useCatalogLoad(
  computed(() => (formalReview.value ? target.value : undefined)),
  ([brandId, batchId], signal) =>
    batchReviewApi.latest(brandId, batchId, signal),
);
const reviewPending = computed(
  () => latestReview.data.value?.status === 'pending',
);
const showConfirmation = computed(() =>
  formalReview.value ? allows('batch.review.submit') : isAdmin.value,
);
const dialog = ref(false);
const reviewing = ref(false);
const retrying = ref(false);
const pageActive = ref(true);
const attested = ref(false);
const reason = ref('');
const failure = ref('');
const dialogError = ref('');
const dismissConfirmation = useDialogDismiss({
  isDirty: () => Boolean(reason.value.trim()) || attested.value,
  isBusy: () => reviewing.value,
  close: () => {
    dialog.value = false;
    attested.value = false;
    reason.value = '';
    dialogError.value = '';
  },
});
let request: AbortController | undefined;
let pendingKey: undefined | { key: string; payload: string };
const job = computed(() => preview.value?.publication?.job);
const activeRelease = computed(() => preview.value?.publication?.active);
const canRetry = computed(
  () =>
    isAdmin.value &&
    !(formalReview.value && job.value?.kind === 'emergency') &&
    (job.value?.state === 'failed' ||
      job.value?.state === 'waiting' ||
      job.value?.state === 'activated'),
);
const failureDetails = computed(() => {
  const current = job.value;
  if (current?.state !== 'failed') return [];
  const code = current.last_error ?? '';
  const result = current.verification;
  const key = Object.hasOwn(publicationErrors, code) ? code : 'generic';
  const details = [$t(`publication.errors.${key}`)];
  if (result?.resource) {
    const { kind, language, slot_key } = result.resource;
    const file =
      current.confirmation_id === preview.value?.confirmation?.id &&
      preview.value.confirmation.matches_preview
        ? preview.value?.attachments.find((item) => item.slot_key === slot_key)
        : undefined;
    details.push(
      $t(`publication.checkResource.${kind}`, {
        language,
        name: file?.display_name || slot_key,
      }),
    );
  }
  if (result?.http_status)
    details.push($t('publication.httpStatus', { status: result.http_status }));
  if (result?.fallback)
    details.push($t(`publication.fallback.${result.fallback}`));
  if (code) details.push(code);
  return details;
});
const readyForConfirmation = computed(
  () =>
    showConfirmation.value &&
    !loading.value &&
    !retrying.value &&
    !error.value &&
    Boolean(preview.value) &&
    !preview.value?.blockers.length &&
    !preview.value?.confirmation?.matches_preview &&
    (!formalReview.value ||
      (!latestReview.loading.value &&
        !latestReview.error.value &&
        !reviewPending.value)),
);
const backLink = computed(() => ({
  name: 'CatalogBatch',
  params: { brandKey: brand.value?.code, batchId: id.value },
  query: route.query,
}));
const logoUrl = computed(() => {
  const file = preview.value?.brand_theme.logo_file_id;
  return brand.value && file ? brandLogoUrl(brand.value.id, file) : undefined;
});
const accent = computed(() => {
  const color = preview.value?.brand_theme.primary_color;
  return color && /^#[\da-f]{6}$/i.test(color) ? color : undefined;
});

const publicationErrors: Record<string, true> = {
  PUBLICATION_FILE_MISMATCH: true,
  PUBLICATION_FILE_UNAVAILABLE: true,
  PUBLICATION_ONLINE_CACHE_POLICY: true,
  PUBLICATION_ONLINE_CONTENT_MISMATCH: true,
  PUBLICATION_ONLINE_HTTP_STATUS: true,
  PUBLICATION_ONLINE_TIMEOUT: true,
  PUBLICATION_ONLINE_TLS: true,
  PUBLICATION_ONLINE_UNREACHABLE: true,
  PUBLICATION_PERMISSION_CHANGED: true,
  PUBLICATION_ROUTE_INVALID: true,
};

watch(target, () => {
  request?.abort();
  request = undefined;
  reviewing.value = false;
  retrying.value = false;
  dialog.value = false;
  failure.value = '';
  dialogError.value = '';
  attested.value = false;
  reason.value = '';
  pendingKey = undefined;
});
onBeforeUnmount(() => request?.abort());
onActivated(() => {
  pageActive.value = true;
});
onDeactivated(() => {
  pageActive.value = false;
});
watch(
  [pageActive, () => job.value?.state, loading, error],
  ([visible, state, busy, problem], _, cleanup) => {
    if (
      !visible ||
      busy ||
      problem ||
      (state !== 'queued' && state !== 'running')
    )
      return;
    const timer = window.setTimeout(reload, 3000);
    cleanup(() => window.clearTimeout(timer));
  },
);

function blockerText(blocker: PublicationBlocker) {
  if (blocker.code === 'REQUIRED_FIELD_MISSING') {
    return $t('publication.blocker.REQUIRED_FIELD_MISSING', {
      field: blocker.label,
      section: blocker.section_label,
    });
  }
  if (blocker.code === 'LANGUAGE_CONTENT_MISSING') {
    return $t('publication.blocker.LANGUAGE_CONTENT_MISSING', {
      languages: blocker.languages?.join(', '),
    });
  }
  if (blocker.code === 'ATTACHMENT_UNAVAILABLE') {
    const item = preview.value?.attachments.find(
      (file) => file.slot_key === blocker.slot_key,
    );
    return $t('publication.blocker.ATTACHMENT_UNAVAILABLE', {
      name: item?.display_name ?? '—',
    });
  }
  return $t(`publication.blocker.${blocker.code}`);
}

function openConfirmation() {
  if (!readyForConfirmation.value) return;
  dialogError.value = '';
  attested.value = false;
  dialog.value = true;
}

function refresh() {
  reload();
  if (formalReview.value) latestReview.reload();
}

async function confirm() {
  const current = preview.value;
  const scope = target.value;
  const note = reason.value.trim();
  if (
    !scope ||
    !current ||
    (!formalReview.value && !note) ||
    !attested.value ||
    reviewing.value ||
    !readyForConfirmation.value
  )
    return;
  const ticket = new AbortController();
  const payload = JSON.stringify([current.preview_digest, note]);
  if (pendingKey?.payload !== payload)
    pendingKey = { payload, key: crypto.randomUUID() };
  request = ticket;
  reviewing.value = true;
  dialogError.value = '';
  try {
    if (formalReview.value) {
      const review = await batchReviewApi.submit(
        ...scope,
        current,
        pendingKey.key,
        ticket.signal,
      );
      if (ticket.signal.aborted) return;
      latestReview.data.value = review;
      dialog.value = false;
      attested.value = false;
      failure.value = '';
      pendingKey = undefined;
      message.success($t('reviews.submitted'));
      refresh();
      if (allowsPage('page.reviews')) {
        void router.push({
          name: 'BatchReview',
          params: { reviewId: review.id },
        });
      }
      return;
    }
    const result = await publicationApi.confirm(
      ...scope,
      current,
      note,
      pendingKey.key,
      ticket.signal,
    );
    if (ticket.signal.aborted) return;
    preview.value = {
      ...current,
      confirmation: { ...result, matches_preview: true },
    };
    dialog.value = false;
    failure.value = '';
    reason.value = '';
    pendingKey = undefined;
    message.success($t('publication.confirmed'));
    reload();
  } catch (problem) {
    if (ticket.signal.aborted) return;
    const explanation = getApiMessage(problem, $t('publication.failed'));
    if ([409, 412].includes(getHttpStatus(problem) ?? 0)) {
      failure.value = explanation;
      dialog.value = false;
      refresh();
    } else {
      dialogError.value = explanation;
    }
  } finally {
    if (request === ticket) {
      request = undefined;
      reviewing.value = false;
    }
  }
}

async function retryBuild() {
  const scope = target.value;
  const candidate = job.value;
  if (
    !scope ||
    !candidate ||
    retrying.value ||
    reviewing.value ||
    !canRetry.value
  )
    return;
  const ticket = new AbortController();
  request = ticket;
  retrying.value = true;
  failure.value = '';
  try {
    const progress = await publicationApi.retry(
      ...scope,
      candidate.confirmation_id,
      ticket.signal,
    );
    if (ticket.signal.aborted) return;
    if (preview.value)
      preview.value = { ...preview.value, publication: progress };
    reload();
  } catch (problem) {
    if (ticket.signal.aborted) return;
    failure.value = getApiMessage(problem, $t('publication.retryFailed'));
    if (getHttpStatus(problem) === 409) reload();
  } finally {
    if (request === ticket) {
      request = undefined;
      retrying.value = false;
    }
  }
}
</script>

<template>
  <CatalogPage
    :brand-id="brand?.id"
    :brand-error="brandError"
    :brand-loading="brandLoading"
    :brand-options="brandOptions"
    :title="$t('publication.preview')"
    :description="$t('publication.subtitle')"
    @brand="workspace.chooseBrand"
    @retry="workspace.reloadBrands"
  >
    <template #back>
      <RouterLink
        v-if="brand"
        :to="backLink"
        class="mb-3 inline-flex items-center gap-1.5 text-sm text-primary hover:underline"
      >
        <ArrowLeft aria-hidden="true" class="size-4" />
        {{ $t('publication.backToBatch') }}
      </RouterLink>
    </template>
    <template #actions>
      <Button :loading="loading" @click="refresh"
        ><template #icon
          ><RotateCw aria-hidden="true" class="size-4" /></template
        >{{ $t('catalog.reload') }}</Button
      >
      <Button
        v-if="showConfirmation && preview"
        type="primary"
        :disabled="!readyForConfirmation"
        @click="openConfirmation"
        ><template #icon
          ><SquareCheckBig aria-hidden="true" class="size-4"
        /></template>
        {{ $t(formalReview ? (isAdmin ? 'reviews.apply' : 'management-requests.submit') : 'publication.confirm') }}
      </Button>
    </template>
    <div class="grid gap-4">
      <Alert
        v-if="failure"
        :message="failure"
        show-icon
        type="warning"
        closable
        @close="failure = ''"
      />
      <Alert v-if="error" :message="error" show-icon type="error" />
      <Alert
        v-if="latestReview.error.value"
        :message="latestReview.error.value"
        show-icon
        type="error"
      />
      <Skeleton v-else-if="loading && !preview" active />
      <div
        v-else-if="preview"
        class="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_320px]"
      >
        <div class="grid min-w-0 gap-4">
          <section
            class="rounded-lg border border-border border-t-4 bg-card px-6 py-5"
            :style="{ borderTopColor: accent }"
          >
            <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div class="flex items-center gap-3">
                <img
                  v-if="logoUrl"
                  :src="logoUrl"
                  alt=""
                  class="h-9 max-w-28 object-contain"
                />
                <span class="text-lg font-semibold">{{
                  preview.identity.brand_name || '—'
                }}</span>
              </div>
              <Tag>{{ preview.locale }}</Tag>
            </div>
            <h2 class="mb-4 break-words text-2xl font-semibold">
              {{
                preview.basic_info.find((field) => field.key === 'product_name')
                  ?.value ?? $t('publication.batteryInformation')
              }}
            </h2>
            <Descriptions
              :column="2"
              class="readonly-descriptions"
              layout="vertical"
              size="small"
            >
              <DescriptionsItem
                v-for="{ key, value } in [
                  { key: 'brandModel', value: preview.identity.model },
                  { key: 'color', value: preview.identity.color },
                  { key: 'batchCode', value: preview.identity.batch_code },
                  {
                    key: 'batchMonth',
                    value: preview.identity.manufacture_month,
                  },
                ]"
                :key="key"
                :label="$t(`catalog.${key}`)"
              >
                <ReadonlyValue :label="$t(`catalog.${key}`)" :value="value" />
              </DescriptionsItem>
            </Descriptions>
          </section>
          <div class="grid items-start gap-4 lg:grid-cols-2">
            <Card
              v-if="!preview.page_content"
              :title="$t('catalog.basics')"
              size="small"
            >
              <Descriptions
                v-if="preview.basic_info.length"
                :column="1"
                size="small"
                layout="vertical"
              >
                <DescriptionsItem
                  v-for="field in preview.basic_info"
                  :key="field.key"
                  :label="$t(`catalog.${field.key}`)"
                >
                  <ReadonlyValue
                    :label="$t(`catalog.${field.key}`)"
                    :value="field.value"
                  />
                </DescriptionsItem>
              </Descriptions>
              <p v-else class="text-sm text-muted-foreground">
                {{ $t('publication.noBasicInfo') }}
              </p>
            </Card>
              <Card
                v-if="Object.keys(summary).length"
                size="small"
                :title="preview.locale === 'zh-CN' ? '顶部摘要' : 'Overview'"
              >
                <dl class="grid gap-2">
                  <div
                    v-for="(value, key) in summary"
                    :key="key"
                    class="grid gap-1 py-1 sm:grid-cols-[1fr_2fr]"
                  >
                    <dt class="text-muted-foreground">
                      {{ $t(`content-editor.summary.${key}`) }}
                    </dt>
                    <dd class="min-w-0 whitespace-pre-wrap break-words">
                      {{ value }}
                    </dd>
                  </div>
                </dl>
              </Card>
            <template v-if="preview.page_content">
              <Card
                v-for="section in preview.page_content.sections.filter(
                  (item) => item.rows.length,
                )"
                :key="section.key"
                size="small"
                :title="`${section.number} ${section.title}`.trim()"
              >
                <dl class="grid gap-2">
                  <div
                    v-for="(row, index) in section.rows"
                    :key="index"
                    class="grid gap-1 border-b border-border py-2 last:border-0 sm:grid-cols-[1fr_2fr]"
                  >
                    <dt class="text-muted-foreground">{{ row.label }}</dt>
                    <dd class="min-w-0 whitespace-pre-wrap break-words">
                      {{ row.value }}
                      <a
                        v-if="row.href"
                        :href="row.href"
                        target="_blank"
                        rel="noopener noreferrer"
                        class="text-primary"
                        >{{ $t('catalog.view') }}</a
                      >
                    </dd>
                  </div>
                </dl>
              </Card>
            </template>
            <Card :title="$t('attachments.title')" size="small">
              <ul
                v-if="preview.attachments.length"
                class="grid list-none gap-3"
              >
                <li
                  v-for="item in preview.attachments"
                  :key="item.slot_key"
                  class="flex items-start justify-between gap-3 rounded-md border border-border p-3"
                >
                  <div class="min-w-0 break-all">
                    <p class="font-medium">{{ item.display_name }}</p>
                    <p class="text-xs text-muted-foreground">
                      {{
                        item.external_url
                          ? $t('files.sourceExternal')
                          : item.version_label || `V${item.version_no}`
                      }}
                    </p>
                    <p
                      v-if="item.description"
                      class="mt-2 whitespace-pre-wrap text-sm"
                    >
                      {{ item.description }}
                    </p>
                  </div>
                  <a
                    v-if="
                      item.available &&
                      (allowsPage('page.files') || item.external_url)
                    "
                    :href="attachmentContentUrl(item)"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="shrink-0 text-primary hover:underline"
                    >{{ $t('files.preview') }}</a
                  >
                  <Tag v-else-if="!item.available" color="red">{{
                    $t('attachments.unavailable')
                  }}</Tag>
                </li>
              </ul>
              <p v-else class="text-sm text-muted-foreground">
                {{ $t('publication.noVisibleAttachments') }}
              </p>
            </Card>
          </div>
        </div>
        <aside class="grid min-w-0 gap-4">
          <Card :title="$t('publication.checklist')" size="small">
            <div class="grid gap-4">
              <Descriptions :column="1" layout="vertical" size="small">
                <DescriptionsItem :label="$t('catalog.draftVersion')">
                  <ReadonlyValue
                    :label="$t('catalog.draftVersion')"
                    :value="`V${preview.draft_version}`"
                  />
                </DescriptionsItem>
                <DescriptionsItem :label="$t('publication.sourceLanguage')">
                  <ReadonlyValue
                    :label="$t('publication.sourceLanguage')"
                    :value="preview.locale"
                  />
                </DescriptionsItem>
                <DescriptionsItem :label="$t('publication.approvedLanguages')">
                  <div
                    v-if="preview.required_languages.length"
                    class="flex flex-wrap gap-y-1"
                  >
                    <Tag
                      v-for="locale in preview.required_languages"
                      :key="locale"
                      >{{ locale }}</Tag
                    >
                  </div>
                  <span v-else>—</span>
                </DescriptionsItem>
                <DescriptionsItem :label="$t('catalog.route')">
                  <ReadonlyValue
                    :label="$t('catalog.route')"
                    :value="preview.public_url"
                  />
                </DescriptionsItem>
                <DescriptionsItem
                  v-if="preview.tls_expires_at"
                  :label="$t('publication.certificateExpiry')"
                >
                  <ReadonlyValue
                    :label="$t('publication.certificateExpiry')"
                    :value="displayTime(preview.tls_expires_at)"
                  />
                </DescriptionsItem>
              </Descriptions>
              <Alert
                v-if="preview.blockers.length"
                :message="$t('publication.blocked')"
                show-icon
                type="warning"
              >
                <template #description>
                  <ul class="mb-0 list-disc space-y-1 pl-4">
                    <li
                      v-for="blocker in preview.blockers"
                      :key="[blocker.code, blocker.slot_key, blocker.section, blocker.key].join('/')"
                    >
                      {{ blockerText(blocker) }}
                    </li>
                  </ul>
                </template>
              </Alert>
              <Tag v-else color="green" class="w-fit">{{
                $t('publication.eligible')
              }}</Tag>
            </div>
          </Card>
          <Card
            v-if="latestReview.data.value"
            :title="$t('reviews.latestReview')"
            size="small"
          >
            <div class="grid gap-2">
              <div>
                <BatchReviewStatusTag :review="latestReview.data.value" />
              </div>
              <p
                v-if="latestReview.data.value.decision_reason"
                class="m-0 whitespace-pre-wrap break-words text-sm text-muted-foreground"
              >
                {{ latestReview.data.value.decision_reason }}
              </p>
              <RouterLink
                v-if="allowsPage('page.reviews')"
                :to="{
                  name: 'BatchReview',
                  params: { reviewId: latestReview.data.value.id },
                }"
                class="text-primary hover:underline"
                >{{ $t('reviews.detail') }}</RouterLink
              >
            </div>
          </Card>
          <Card
            v-if="preview.confirmation"
            :title="$t('publication.buildProgress')"
            size="small"
          >
            <div class="grid gap-3">
              <div>
                <p class="font-medium">
                  {{
                    $t('publication.confirmedVersion', {
                      version: preview.confirmation.draft_version,
                    })
                  }}
                </p>
                <p class="text-sm text-muted-foreground">
                  {{ displayTime(preview.confirmation.confirmed_at) }}
                </p>
              </div>
              <Alert
                v-if="job"
                :message="$t(`publication.buildState.${job.state}`)"
                :type="
                  job.state === 'failed'
                    ? 'error'
                    : job.state === 'verified'
                      ? 'success'
                      : 'info'
                "
                show-icon
              >
                <template v-if="failureDetails.length" #description>
                  <p
                    v-for="detail in failureDetails"
                    :key="detail"
                    class="break-words"
                  >
                    {{ detail }}
                  </p>
                </template>
              </Alert>
              <div
                v-if="activeRelease"
                class="rounded-md border border-border p-3 text-sm"
              >
                <p class="font-medium">
                  {{
                    $t(
                      activeRelease.verified_at
                        ? 'publication.activeRelease'
                        : 'publication.unverifiedRelease',
                      {
                        version: activeRelease.draft_version,
                        generation: activeRelease.generation,
                      },
                    )
                  }}
                </p>
                <p class="text-muted-foreground">
                  {{
                    displayTime(
                      activeRelease.verified_at ?? activeRelease.activated_at,
                    )
                  }}
                </p>
              </div>
              <Button
                v-if="canRetry"
                :loading="retrying"
                class="w-fit"
                @click="retryBuild"
                ><template #icon
                  ><Play aria-hidden="true" class="size-4"
                /></template>
                {{
                  $t(
                    job?.state === 'waiting'
                      ? 'publication.startBuild'
                      : job?.state === 'activated'
                        ? 'publication.verifyExisting'
                        : 'publication.retryBuild',
                  )
                }}
              </Button>
            </div>
          </Card>
        </aside>
      </div>
    </div>
    <Modal
      :open="dialog"
      :title="$t(formalReview ? (isAdmin ? 'reviews.apply' : 'management-requests.submit') : 'publication.confirm')"
      width="min(620px, calc(100vw - 32px))"
      :body-style="{ maxHeight: '68dvh', overflowY: 'auto' }"
      :closable="!reviewing"
      :keyboard="!reviewing"
      :mask-closable="!reviewing"
      :cancel-text="$t('catalog.cancel')"
      :cancel-button-props="{
        disabled: reviewing,
        icon: h(X, { class: 'size-4' }),
      }"
      :ok-text="
        $t(formalReview ? (isAdmin ? 'reviews.apply' : 'management-requests.submit') : 'publication.confirmAction')
      "
      :ok-button-props="{
        disabled:
          !readyForConfirmation ||
          !attested ||
          (!formalReview && !reason.trim()),
        icon: h(SquareCheckBig, { class: 'size-4' }),
      }"
      :confirm-loading="reviewing"
      centered
      @cancel="dismissConfirmation"
      @ok="confirm"
    >
      <Form
        v-if="preview"
        layout="vertical"
        :disabled="reviewing"
        class="grid gap-4"
      >
        <div class="rounded-md border border-border p-3">
          <p class="font-medium">
            {{ preview.identity.brand_name }} · {{ preview.identity.model }} ·
            {{ preview.identity.color }} · {{ preview.identity.batch_code }}
          </p>
          <p class="mt-1 break-all text-sm text-muted-foreground">
            {{ preview.public_url }}
          </p>
          <p class="mt-1 text-sm">
            {{
              $t('publication.confirmSummary', {
                version: preview.draft_version,
                languages: preview.required_languages.join(', '),
              })
            }}
          </p>
        </div>
        <Alert
          :message="
            $t(
              formalReview ? 'reviews.submitHint' : 'publication.awaitingBuild',
            )
          "
          show-icon
          type="info"
        />
        <FormItem
          v-if="!formalReview"
          :label="$t('publication.reason')"
          html-for="publication-reason"
          class="!mb-0"
          required
        >
          <Input.TextArea
            id="publication-reason"
            v-model:value="reason"
            :maxlength="500"
            :rows="3"
          />
        </FormItem>
        <Checkbox v-model:checked="attested">{{
          $t(
            formalReview
              ? 'reviews.submitAttested'
              : 'publication.materialsAttested',
          )
        }}</Checkbox>
        <Alert
          v-if="dialogError"
          :message="dialogError"
          show-icon
          type="error"
        />
      </Form>
    </Modal>
  </CatalogPage>
</template>
