<script lang="ts" setup>
import { computed, h, onBeforeUnmount, ref, useTemplateRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  ArrowLeft,
  Check,
  Copy,
  Eye,
  History,
  Link2,
  QrCode,
  RotateCw,
  SquarePen,
  Trash2,
  X,
} from '@vben/icons';
import { useUserStore } from '@vben/stores';

import { useClipboard } from '@vueuse/core';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  DescriptionsItem,
  message,
  Popconfirm,
  Skeleton,
  Tag,
} from 'ant-design-vue';

import { batchReviewApi } from '#/api/core/batch-reviews';
import { catalogApi } from '#/api/core/catalog';
import { getApiMessage } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import BatchAttachments from './batch-attachments.vue';
import BatchDeleteDialog from './batch-delete-dialog.vue';
import BatchEditor from './batch-editor.vue';
import BatchLegacyRoutes from './batch-legacy-routes.vue';
import BatchPublicationHistory from './batch-publication-history.vue';
import BatchReviewStatusTag from './batch-review-status.vue';
import {
  describeDraftSource,
  draftStates,
  publicationStates,
} from './catalog-choices';
import CatalogPage from './catalog-page.vue';
import {
  basicFields,
  batchListBackLocation,
  displayTime,
  paramText,
  useCatalogBrand,
  useCatalogLoad,
} from './catalog-state';
import ContentEditorDrawer from './content-editor-drawer.vue';

const route = useRoute();
const router = useRouter();
const showDeletion = ref(false);
const editor = useTemplateRef('editor');
const contentEditor = useTemplateRef('contentEditor');
const legacyRoutes = useTemplateRef('legacyRoutes');
const userStore = useUserStore();
const { allows, allowsPage } = useStaffPermissions();
const { copied, copy } = useClipboard({ legacy: true });
const workspace = useCatalogBrand('CatalogBatches');
const { brand, brandError, brandLoading, brandOptions } = workspace;
const assigning = ref(false);
const assignError = ref('');
let assignController: AbortController | undefined;
let assignSequence = 0;
const id = computed(() => paramText(route.params.batchId));
const batchTarget = computed(() =>
  brand.value && id.value ? ([brand.value.id, id.value] as const) : undefined,
);
const {
  data: batch,
  error,
  loading,
  reload,
} = useCatalogLoad(batchTarget, ([brandId, batchId], signal) =>
  catalogApi.batch(brandId, batchId, signal),
);
const latestReview = useCatalogLoad(batchTarget, ([brandId, batchId], signal) =>
  batchReviewApi.latest(brandId, batchId, signal),
);
function refreshBatch() {
  reload();
  latestReview.reload();
}
const canEdit = computed(
  () =>
    brand.value?.status === 'active' &&
    batch.value?.status === 'active' &&
    batch.value.draft_state !== 'pending_review',
);
function openScanEditor(event?: MouseEvent) {
  if (!brand.value || !batch.value) return;
  contentEditor.value?.open(
    {
      mode: 'batch',
      id: batch.value.id,
      brandId: brand.value.id,
      brandCode: brand.value.code,
      brandName: brand.value.internal_name,
      readonly: !canEdit.value,
    },
    event?.currentTarget instanceof HTMLElement
      ? event.currentTarget
      : undefined,
  );
}

watch(
  [contentEditor, batch, brand, () => route.query.edit],
  ([drawer, current, currentBrand, edit]) => {
    if (!drawer || !current || !currentBrand || edit !== 'scan') return;
    openScanEditor();
    void router.replace({ query: { ...route.query, edit: undefined } });
  },
  { flush: 'post' },
);
const draft = computed(() =>
  draftStates().find((item) => item.value === batch.value?.draft_state),
);
const publication = computed(() =>
  publicationStates().find(
    (item) => item.value === batch.value?.published_state,
  ),
);
const isAdmin = computed(
  () => userStore.userInfo?.roles?.includes('admin') === true,
);
const canAssignRoute = computed(
  () =>
    isAdmin.value &&
    brand.value?.status === 'active' &&
    batch.value?.status === 'active' &&
    !batch.value.route,
);
const canViewLegacyRoutes = computed(
  () => isAdmin.value && Boolean(batch.value?.route),
);

watch(batchTarget, () => {
  showDeletion.value = false;
  assignSequence += 1;
  assignController?.abort();
  assignController = undefined;
  assigning.value = false;
  assignError.value = '';
});

onBeforeUnmount(() => {
  assignSequence += 1;
  assignController?.abort();
});

function isCurrentTarget(brandId: string, batchId: string) {
  return brand.value?.id === brandId && id.value === batchId;
}

async function assignRoute() {
  const currentBrand = brand.value;
  const currentBatch = batch.value;
  if (
    !currentBrand ||
    !currentBatch ||
    !currentBrand.primary_domain ||
    !canAssignRoute.value ||
    assigning.value
  )
    return;
  const controller = new AbortController();
  assignController?.abort();
  assignController = controller;
  const sequence = ++assignSequence;
  assigning.value = true;
  assignError.value = '';
  try {
    const result = await catalogApi.assignBatchRoute(
      currentBrand.id,
      currentBatch.id,
      controller.signal,
    );
    if (
      controller.signal.aborted ||
      sequence !== assignSequence ||
      !isCurrentTarget(currentBrand.id, currentBatch.id)
    )
      return;
    if (
      batch.value &&
      result.canonical_url &&
      result.route_id &&
      result.state !== 'unassigned'
    ) {
      batch.value = {
        ...batch.value,
        route: {
          id: result.route_id,
          state: result.state,
          url: result.canonical_url,
        },
      };
    }
    message.success($t('catalog.assignRouteSuccess'));
    reload();
  } catch (reason) {
    if (
      controller.signal.aborted ||
      sequence !== assignSequence ||
      !isCurrentTarget(currentBrand.id, currentBatch.id)
    )
      return;
    assignError.value = getApiMessage(reason, $t('catalog.assignRouteFailed'));
  } finally {
    if (assignController === controller) assignController = undefined;
    if (sequence === assignSequence) assigning.value = false;
  }
}

async function copyRoute() {
  const url = batch.value?.route?.url;
  if (!url || !isAdmin.value) return;
  try {
    await copy(url);
    if (copied.value) message.success($t('catalog.routeCopied'));
    else message.error($t('catalog.routeCopyFailed'));
  } catch {
    message.error($t('catalog.routeCopyFailed'));
  }
}

function finishDeletion() {
  if (!brand.value) return;
  void router.replace(batchListBackLocation(route));
}
</script>

<template>
  <CatalogPage
    :brand-error="brandError"
    :brand-id="brand?.id"
    :brand-loading="brandLoading"
    :brand-options="brandOptions"
    :description="$t('catalog.batchDetailDescription')"
    :title="$t('catalog.batchDetail')"
    @brand="workspace.chooseBrand"
    @retry="workspace.reloadBrands"
  >
    <template #back>
      <RouterLink
        v-if="brand"
        class="mb-3 inline-flex items-center gap-1.5 text-sm text-primary hover:underline"
        :to="batchListBackLocation(route)"
      >
        <ArrowLeft aria-hidden="true" class="size-4" />
        {{ $t('catalog.resetSelection') }}
      </RouterLink>
    </template>
    <template #actions>
      <BatchPublicationHistory
        v-if="brand && batch"
        :key="`${brand.id}:${batch.id}`"
        :brand-id="brand.id"
        :batch-id="batch.id"
        @changed="refreshBatch"
      />
      <RouterLink
        v-if="isAdmin && brand && batch && allowsPage('page.links')"
        v-slot="{ navigate }"
        :to="{
          name: 'CatalogLinksHome',
          query: { brand: brand.code, q: batch.batch_code },
        }"
        custom
      >
        <Button @click="navigate"
          ><template #icon
            ><QrCode aria-hidden="true" class="size-4" /></template
          >{{ $t('qr.title') }}</Button
        >
      </RouterLink>
      <RouterLink
        v-if="brand && batch"
        v-slot="{ navigate }"
        :to="{
          name: 'CatalogBatchPublicationPreview',
          params: { brandKey: brand.code, batchId: batch.id },
          query: route.query,
        }"
        custom
      >
        <Button @click="navigate"
          ><template #icon><Eye aria-hidden="true" class="size-4" /></template
          >{{ $t('publication.preview') }}</Button
        >
      </RouterLink>
      <Button
        v-if="canEdit && allows('batch.edit')"
        @click="editor?.open(batch)"
        ><template #icon
          ><SquarePen aria-hidden="true" class="size-4" /></template
        >{{ $t('content-editor.batchIdentityEdit') }}</Button
      >
      <Button
        v-if="canEdit && allows('batch.content.edit')"
        type="primary"
        @click="openScanEditor"
        ><template #icon
          ><SquarePen aria-hidden="true" class="size-4" /></template
        >{{ $t('content-editor.batchEdit') }}</Button
      >
      <Button
        v-if="brand && batch && (isAdmin || batch.usage_class === 'test')"
        danger
        @click="showDeletion = true"
        ><template #icon><Trash2 aria-hidden="true" class="size-4" /></template>
        {{ $t('batch-deletion.open') }}
      </Button>
    </template>
    <Alert v-if="error" :message="error" show-icon type="error">
      <template #action>
        <Button size="small" @click="refreshBatch"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Skeleton v-else-if="loading && !batch" active />
    <div
      v-else-if="batch && brand"
      class="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_254px]"
    >
      <div class="min-w-0 space-y-4">
        <Card :title="$t('catalog.batchIdentity')" size="small">
          <Descriptions
            :column="{ xs: 1, sm: 2 }"
            class="readonly-descriptions"
            layout="vertical"
            size="small"
          >
            <DescriptionsItem
              v-for="{ key, value } in [
                { key: 'brand', value: brand.internal_name },
                { key: 'factoryModel', value: batch.factory_model },
                { key: 'brandModel', value: batch.brand_model },
                {
                  key: 'color',
                  value: batch.color_names?.join(' / ') || batch.color_name,
                },
                { key: 'batchMonth', value: batch.manufacture_month },
                { key: 'batchCode', value: batch.batch_code },
                {
                  key: 'batchOwner',
                  value: batch.owner?.display_name ?? $t('catalog.unassigned'),
                },
                {
                  key: 'usage',
                  value: $t(
                    batch.usage_class === 'test'
                      ? 'catalog.test'
                      : 'catalog.production',
                  ),
                },
              ]"
              :key="key"
              :label="$t(`catalog.${key}`)"
            >
              <ReadonlyValue :label="$t(`catalog.${key}`)" :value="value" />
            </DescriptionsItem>
          </Descriptions>
        </Card>
        <Card :title="$t('catalog.versionStatus')" size="small">
          <Descriptions
            :column="{ xs: 1, sm: 2 }"
            class="readonly-descriptions"
            layout="vertical"
            size="small"
          >
            <DescriptionsItem :label="$t('catalog.drafts')">
              <Tag :color="draft?.color">{{ draft?.label ?? '—' }}</Tag>
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.publishedState')">
              <Tag :color="publication?.color">{{
                publication?.label ?? '—'
              }}</Tag>
            </DescriptionsItem>
            <DescriptionsItem
              v-if="latestReview.data.value"
              :label="$t('reviews.latestReview')"
            >
              <BatchReviewStatusTag :review="latestReview.data.value" />
              <RouterLink
                v-if="allowsPage('page.reviews')"
                :to="{
                  name: 'BatchReview',
                  params: { reviewId: latestReview.data.value.id },
                }"
                class="text-primary hover:underline"
                >{{ $t('reviews.detail') }}</RouterLink
              >
              <p
                v-if="latestReview.data.value.decision_reason"
                class="mb-0 mt-2 whitespace-pre-wrap break-words text-muted-foreground"
              >
                {{ latestReview.data.value.decision_reason }}
              </p>
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.draftVersion')">
              <ReadonlyValue
                :label="$t('catalog.draftVersion')"
                :value="batch.draft_version"
              />
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.basicSource')">
              <ReadonlyValue
                :label="$t('catalog.basicSource')"
                :value="
                  batch.source
                    ? describeDraftSource(batch.source)
                    : $t('catalog.noBasicSource')
                "
              />
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.route')">
              <div v-if="batch.route" class="w-full min-w-0 space-y-1.5">
                <ReadonlyValue
                  :label="$t('catalog.route')"
                  :value="batch.route.url"
                />
                <div class="flex min-w-0 flex-wrap items-start gap-x-2">
                  <Button
                    v-if="isAdmin"
                    size="small"
                    type="link"
                    @click="copyRoute"
                  >
                    <template #icon><Copy class="size-3.5" /></template>
                    {{ $t('catalog.copyRoute') }}
                  </Button>
                  <Button
                    v-if="canViewLegacyRoutes"
                    size="small"
                    type="link"
                    @click="legacyRoutes?.open()"
                    ><template #icon
                      ><History aria-hidden="true" class="size-4"
                    /></template>
                    {{ $t('catalog.legacyRoutes') }}
                  </Button>
                </div>
                <div class="flex flex-wrap gap-1">
                  <Tag v-if="batch.route.state === 'reserved'" color="blue">{{
                    $t('catalog.routeReserved')
                  }}</Tag>
                </div>
              </div>
              <Tag v-else color="orange">{{ $t('catalog.noPublicRoute') }}</Tag>
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.recentChange')">
              <ReadonlyValue
                :label="$t('catalog.recentChange')"
                :value="`${batch.updated_by_name ?? '—'} · ${displayTime(batch.updated_at)}`"
              />
            </DescriptionsItem>
          </Descriptions>
        </Card>
        <Card :title="$t('catalog.basics')" size="small">
          <Descriptions
            :column="{ xs: 1, sm: 2 }"
            class="readonly-descriptions"
            layout="vertical"
            size="small"
          >
            <DescriptionsItem
              v-for="field in basicFields"
              :key="field"
              :label="$t(`catalog.${field}`)"
            >
              <ReadonlyValue
                :label="$t(`catalog.${field}`)"
                :value="batch.basic_info[field]"
              />
            </DescriptionsItem>
          </Descriptions>
        </Card>
        <BatchAttachments
          :key="batch.id"
          :brand-id="brand.id"
          :batch-id="batch.id"
          :editable="canEdit && allows('batch.attachments.edit')"
          :version="batch.draft_version"
          @saved="refreshBatch"
        />
      </div>
      <Card :title="$t('catalog.batchStatus')" size="small">
        <div class="space-y-3">
          <div class="flex flex-wrap gap-1">
            <Tag v-if="batch.status === 'archived'">{{
              $t('catalog.archivedReadonly')
            }}</Tag>
            <Tag :color="batch.route ? 'blue' : 'orange'">{{
              batch.route?.state === 'reserved'
                ? $t('catalog.routeReserved')
                : $t(
                    batch.route
                      ? 'catalog.routeAssigned'
                      : 'catalog.noPublicRoute',
                  )
            }}</Tag>
          </div>
          <div class="border-t border-border pt-3 text-sm">
            <div class="text-muted-foreground">
              {{ $t('catalog.publishedState') }}
            </div>
            <Tag class="mt-1" :color="publication?.color">{{
              publication?.label ?? '—'
            }}</Tag>
          </div>
          <div
            v-if="batch.route?.state === 'reserved'"
            class="border-t border-border pt-3 text-xs text-muted-foreground"
          >
            {{ $t('catalog.routeUnpublishedHint') }}
          </div>
          <div
            v-else-if="canAssignRoute"
            class="space-y-2 border-t border-border pt-3"
          >
            <template v-if="brand.primary_domain">
              <p class="text-xs text-muted-foreground">
                {{
                  $t('catalog.assignRouteHelp', {
                    domain: brand.primary_domain,
                  })
                }}
              </p>
              <Popconfirm
                :cancel-button-props="{ icon: h(X, { class: 'size-4' }) }"
                :cancel-text="$t('catalog.cancel')"
                :disabled="assigning"
                :ok-button-props="{ icon: h(Link2, { class: 'size-4' }) }"
                :ok-text="$t('catalog.assignRouteOk')"
                :title="$t('catalog.assignRouteConfirm')"
                @confirm="assignRoute"
              >
                <Button
                  block
                  :disabled="assigning"
                  :loading="assigning"
                  type="primary"
                  ><template #icon
                    ><Check aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('catalog.assignRoute') }}
                </Button>
              </Popconfirm>
            </template>
            <template v-else>
              <Alert
                :message="$t('catalog.routeDomainRequired')"
                show-icon
                type="warning"
              />
              <Button block disabled
                ><template #icon
                  ><Check aria-hidden="true" class="size-4" /></template
                >{{ $t('catalog.assignRoute') }}</Button
              >
            </template>
            <Alert
              v-if="assignError"
              :message="assignError"
              show-icon
              type="error"
            />
          </div>
        </div>
      </Card>
      <BatchEditor
        :key="batch.id"
        ref="editor"
        :brand="brand"
        @saved="refreshBatch"
      />
    </div>
    <ContentEditorDrawer ref="contentEditor" @saved="refreshBatch" />
    <BatchLegacyRoutes
      v-if="canViewLegacyRoutes && brand && batch"
      :key="`${brand.id}:${batch.id}`"
      ref="legacyRoutes"
      :batch-id="batch.id"
      :brand-id="brand.id"
    />
    <BatchDeleteDialog
      v-if="brand && batch && (isAdmin || batch.usage_class === 'test')"
      :key="batch.id"
      v-model:open="showDeletion"
      :batch-id="batch.id"
      :brand-id="brand.id"
      @deleted="finishDeletion"
    />
  </CatalogPage>
</template>
