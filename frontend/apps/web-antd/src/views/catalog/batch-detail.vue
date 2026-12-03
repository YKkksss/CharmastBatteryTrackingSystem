<script lang="ts" setup>
import { computed, useTemplateRef } from 'vue';
import { useRoute } from 'vue-router';

import {
  Alert,
  Button,
  Card,
  Descriptions,
  DescriptionsItem,
  Skeleton,
  Tag,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { $t } from '#/locales';

import BatchEditor from './batch-editor.vue';
import {
  describeDraftSource,
  draftStates,
  publicationStates,
} from './catalog-choices';
import CatalogPage from './catalog-page.vue';
import {
  basicFields,
  displayTime,
  paramText,
  useCatalogBrand,
  useCatalogLoad,
} from './catalog-state';

const route = useRoute();
const editor = useTemplateRef('editor');
const workspace = useCatalogBrand('CatalogBatches');
const { brand, brandError, brandLoading, brandOptions } = workspace;
const id = computed(() => paramText(route.params.batchId));
const key = computed(() =>
  brand.value && id.value ? ([brand.value.id, id.value] as const) : undefined,
);
const {
  data: batch,
  error,
  loading,
  reload,
} = useCatalogLoad(key, ([brandId, batchId], signal) =>
  catalogApi.batch(brandId, batchId, signal),
);
const canEdit = computed(
  () =>
    brand.value?.status === 'active' &&
    batch.value?.status === 'active' &&
    batch.value.draft_state !== 'pending_review',
);
const draft = computed(() =>
  draftStates().find((item) => item.value === batch.value?.draft_state),
);
const publication = computed(() =>
  publicationStates().find(
    (item) => item.value === batch.value?.published_state,
  ),
);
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
        class="mb-3 inline-block text-sm text-primary hover:underline"
        :to="{
          name: 'CatalogBatches',
          params: { brandKey: brand.code },
          query: route.query,
        }"
      >
        {{ $t('catalog.resetSelection') }}
      </RouterLink>
    </template>
    <template #actions>
      <Button v-if="canEdit" type="primary" @click="editor?.open(batch)">{{
        $t('catalog.editBatch')
      }}</Button>
    </template>
    <Alert v-if="error" :message="error" show-icon type="error">
      <template #action>
        <Button size="small" @click="reload">{{ $t('catalog.reload') }}</Button>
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
            layout="vertical"
            size="small"
          >
            <DescriptionsItem :label="$t('catalog.brand')">{{
              brand.internal_name
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.factoryModel')">{{
              batch.factory_model
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.brandModel')">{{
              batch.brand_model
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.color')">{{
              batch.color_name
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.batchMonth')">{{
              batch.manufacture_month
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.batchCode')">{{
              batch.batch_code
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.batchOwner')">{{
              batch.owner?.display_name ?? $t('catalog.unassigned')
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.usage')">{{
              $t(
                batch.usage_class === 'test'
                  ? 'catalog.test'
                  : 'catalog.production',
              )
            }}</DescriptionsItem>
          </Descriptions>
        </Card>
        <Card :title="$t('catalog.versionStatus')" size="small">
          <Descriptions
            :column="{ xs: 1, sm: 2 }"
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
            <DescriptionsItem :label="$t('catalog.draftVersion')">{{
              batch.draft_version
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.basicSource')">
              <Tag v-if="batch.source" color="blue">{{
                describeDraftSource(batch.source)
              }}</Tag>
              <template v-else>{{ $t('catalog.noBasicSource') }}</template>
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.route')">
              <span class="break-all">{{
                batch.route?.url ?? $t('catalog.noPublicRoute')
              }}</span>
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.recentChange')">
              {{ batch.updated_by_name ?? '—' }} ·
              {{ displayTime(batch.updated_at) }}
            </DescriptionsItem>
          </Descriptions>
        </Card>
        <Card :title="$t('catalog.basics')" size="small">
          <Descriptions
            :column="{ xs: 1, sm: 2 }"
            layout="vertical"
            size="small"
          >
            <DescriptionsItem
              v-for="field in basicFields"
              :key="field"
              :label="$t(`catalog.${field}`)"
            >
              <span class="whitespace-pre-wrap break-words">{{
                batch.basic_info[field] ?? '—'
              }}</span>
            </DescriptionsItem>
          </Descriptions>
        </Card>
      </div>
      <Card :title="$t('catalog.batchStatus')" size="small">
        <Tag v-if="batch.status === 'archived'">{{
          $t('catalog.archivedReadonly')
        }}</Tag>
        <Tag v-if="!batch.route" color="orange">{{
          $t('catalog.noPublicRoute')
        }}</Tag>
        <div
          class="mt-3 border-t border-border pt-3 text-sm text-muted-foreground"
        >
          {{ publication?.label ?? '—' }}
        </div>
      </Card>
      <BatchEditor
        :key="batch.id"
        ref="editor"
        :brand="brand"
        @saved="reload"
      />
    </div>
  </CatalogPage>
</template>
