<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { CatalogVariant } from '#/api/core/catalog';

import { computed, ref, useTemplateRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  Alert,
  Button,
  Card,
  Descriptions,
  DescriptionsItem,
  Empty,
  Input,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { $t } from '#/locales';

import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import IdentityEditor from './identity-editor.vue';
import ModelDefaultEditor from './model-default-editor.vue';
import {
  displayTime,
  paramText,
  useCatalogBrand,
  useCatalogLoad,
} from './catalog-state';

const route = useRoute();
const router = useRouter();
const modelEditor = useTemplateRef('modelEditor');
const variantEditor = useTemplateRef('variantEditor');
const defaultsEditor = useTemplateRef('defaultsEditor');
const workspace = useCatalogBrand('CatalogModels');
const { brand, brandError, brandLoading, brandOptions } = workspace;
const modelId = computed(() => paramText(route.params.modelId));
const modelKey = computed(() =>
  brand.value && modelId.value
    ? ([brand.value.id, modelId.value] as const)
    : undefined,
);
const modelLoad = useCatalogLoad(modelKey, ([id, model], signal) =>
  catalogApi.model(id, model, signal),
);
const { data: model, error: modelError, loading: modelLoading } = modelLoad;
const {
  data: defaults,
  error: defaultsError,
  loading: defaultsLoading,
  reload: reloadDefaults,
} = useCatalogLoad(modelKey, ([brandId, id], signal) =>
  catalogApi.modelDefaults(brandId, id, signal),
);
const canEdit = computed(
  () => brand.value?.status === 'active' && model.value?.status === 'active',
);
const page = ref(1);
const pageSize = ref(20);
const term = ref('');
const search = ref('');
watch(modelKey, () => {
  page.value = 1;
  term.value = '';
  search.value = '';
});
const tableKey = computed(() =>
  modelKey.value
    ? ([modelKey.value, term.value, page.value, pageSize.value] as const)
    : undefined,
);
const { data, error, loading, reload } = useCatalogLoad(
  tableKey,
  ([[id, modelId], q, current, size], signal) =>
    catalogApi.variants(
      id,
      modelId,
      { q: q || undefined, page: current, page_size: size },
      signal,
    ),
);
const columns = computed<TableColumnsType<CatalogVariant>>(() => [
  { title: $t('catalog.colorName'), dataIndex: 'color_name', width: 160 },
  { title: $t('catalog.colorKey'), dataIndex: 'color_key', width: 165 },
  { title: $t('catalog.relatedBatches'), dataIndex: 'batch_count', width: 100 },
  { title: $t('catalog.status'), key: 'status', width: 90 },
  { title: $t('catalog.operations'), key: 'action', width: 105 },
]);

function filter() {
  term.value = search.value.trim();
  page.value = 1;
}

function paginate(current: number, size: number) {
  page.value = current;
  pageSize.value = size;
}

function openBatches() {
  if (!brand.value || !model.value) return;
  void router.push({
    name: 'CatalogBatches',
    params: { brandKey: brand.value.code },
    query: { model_id: model.value.id },
  });
}

function onVariantSaved() {
  reload();
  modelLoad.reload();
}

function editVariant(id: string) {
  const variant = data.value?.items.find((item) => item.id === id);
  if (variant) variantEditor.value?.open(variant);
}
</script>

<template>
  <CatalogPage
    :brand-error="brandError"
    :brand-id="brand?.id"
    :brand-loading="brandLoading"
    :brand-options="brandOptions"
    :description="$t('catalog.modelDetailDescription')"
    :title="$t('catalog.modelDetail')"
    @brand="workspace.chooseBrand"
    @retry="workspace.reloadBrands"
  >
    <template #back>
      <RouterLink
        v-if="brand"
        class="mb-3 inline-block text-sm text-primary hover:underline"
        :to="{
          name: 'CatalogModels',
          params: { brandKey: brand.code },
          query: route.query,
        }"
      >
        {{ $t('catalog.resetSelection') }}
      </RouterLink>
    </template>
    <template #actions>
      <Button v-if="model" @click="openBatches">{{
        $t('catalog.relatedBatches')
      }}</Button>
      <Button v-if="canEdit" @click="modelEditor?.open(model)">{{
        $t('catalog.editModel')
      }}</Button>
      <Button v-if="canEdit" @click="defaultsEditor?.open()">{{
        $t('catalog.editModelDefaults')
      }}</Button>
      <Button v-if="canEdit" type="primary" @click="variantEditor?.open()">{{
        $t('catalog.addColor')
      }}</Button>
    </template>
    <Alert v-if="modelError" :message="modelError" show-icon type="error">
      <template #action>
        <Button size="small" @click="modelLoad.reload">{{
          $t('catalog.reload')
        }}</Button>
      </template>
    </Alert>
    <Skeleton v-else-if="modelLoading && !model" active />
    <div
      v-else-if="model && brand"
      class="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_254px]"
    >
      <div class="min-w-0 space-y-4">
        <Card :title="$t('catalog.modelIdentity')" size="small">
          <Descriptions
            :column="{ xs: 1, sm: 2 }"
            layout="vertical"
            size="small"
          >
            <DescriptionsItem :label="$t('catalog.factoryModel')">{{
              model.factory_model
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.brandModel')">{{
              model.brand_model
            }}</DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.modelKey')"
              ><code class="break-all">{{
                model.model_key
              }}</code></DescriptionsItem
            >
            <DescriptionsItem :label="$t('catalog.recentChange')">
              {{ model.updated_by_name ?? '—' }} ·
              {{ displayTime(model.updated_at) }}
            </DescriptionsItem>
          </Descriptions>
        </Card>
        <section
          class="overflow-hidden rounded-lg border border-border bg-card"
        >
          <header
            class="flex flex-wrap items-center justify-between gap-2 px-4 py-3"
          >
            <h2 class="font-semibold">{{ $t('catalog.colorList') }}</h2>
            <form
              class="flex flex-wrap items-center gap-2"
              @submit.prevent="filter"
            >
              <Input
                v-model:value="search"
                class="!w-44"
                :aria-label="$t('catalog.colorSearch')"
                :maxlength="120"
                :placeholder="$t('catalog.colorSearch')"
                allow-clear
              />
              <Button html-type="submit">{{ $t('catalog.filter') }}</Button>
            </form>
          </header>
          <Alert
            v-if="error"
            class="m-3"
            :message="error"
            show-icon
            type="error"
          >
            <template #action>
              <Button size="small" @click="reload">{{
                $t('catalog.reload')
              }}</Button>
            </template>
          </Alert>
          <Skeleton
            v-if="loading && !data"
            class="px-4 py-4"
            :paragraph="{ rows: 4 }"
            active
          />
          <Table
            v-else-if="data"
            class="catalog-table"
            :columns="columns"
            :data-source="data.items"
            :loading="{ spinning: loading, delay: 200 }"
            :pagination="false"
            :scroll="{ x: 620 }"
            row-key="id"
          >
            <template #emptyText>
              <Empty
                :description="$t(term ? 'catalog.noMatch' : 'catalog.noItems')"
                :image="Empty.PRESENTED_IMAGE_SIMPLE"
              />
            </template>
            <template #bodyCell="{ column, record }">
              <Tag
                v-if="column.key === 'status'"
                :color="record.status === 'active' ? 'blue' : undefined"
              >
                {{
                  $t(
                    record.status === 'active'
                      ? 'catalog.active'
                      : 'catalog.archived',
                  )
                }}
              </Tag>
              <Button
                v-else-if="
                  column.key === 'action' &&
                  canEdit &&
                  record.status === 'active'
                "
                type="link"
                size="small"
                @click="editVariant(record.id)"
              >
                {{ $t('catalog.editColor') }}
              </Button>
            </template>
          </Table>
          <CatalogPagination
            v-if="data"
            :current="page"
            :page-size="pageSize"
            :total="data.total"
            @change="paginate"
          />
        </section>
        <Card :title="$t('catalog.defaultVersions')" size="small">
          <Alert
            v-if="defaultsError"
            :message="defaultsError"
            show-icon
            type="error"
          >
            <template #action>
              <Button size="small" @click="reloadDefaults">{{
                $t('catalog.reload')
              }}</Button>
            </template>
          </Alert>
          <Skeleton
            v-else-if="defaultsLoading && !defaults"
            :paragraph="false"
            active
          />
          <Descriptions
            v-else-if="defaults"
            :column="{ xs: 1, sm: 2 }"
            layout="vertical"
            size="small"
          >
            <DescriptionsItem :label="$t('catalog.modelDefaultVersion')">
              {{ defaults.version }}
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.adoptedVersion')">
              <Tag v-if="defaults.adopted_version !== null" color="blue">{{
                defaults.adopted_version
              }}</Tag>
              <template v-else>{{ $t('catalog.noAdoptedVersion') }}</template>
            </DescriptionsItem>
            <DescriptionsItem :label="$t('catalog.inherit')">
              {{ $t('catalog.brandTemplate') }} · {{ brand.internal_name }}
            </DescriptionsItem>
          </Descriptions>
        </Card>
      </div>
      <Card :title="$t('catalog.batchStatus')" size="small">
        <Tag :color="model.status === 'active' ? 'blue' : undefined">
          {{
            $t(
              model.status === 'active'
                ? 'catalog.active'
                : 'catalog.archivedReadonly',
            )
          }}
        </Tag>
        <div
          class="mt-3 border-t border-border pt-3 text-sm text-muted-foreground"
        >
          {{ $t('catalog.variantsCount', { count: model.variant_count }) }}
        </div>
      </Card>
      <IdentityEditor
        :key="`model-${model.id}`"
        ref="modelEditor"
        :brand="brand"
        @saved="modelLoad.reload"
      />
      <IdentityEditor
        :key="`color-${model.id}`"
        ref="variantEditor"
        :brand="brand"
        :model="model"
        @saved="onVariantSaved"
      />
      <ModelDefaultEditor
        v-if="canEdit"
        :key="`defaults-${model.id}`"
        ref="defaultsEditor"
        :brand-id="brand.id"
        :model="model"
        @saved="reloadDefaults"
      />
    </div>
  </CatalogPage>
</template>
