<script lang="ts" setup>
import type { ProductTemplate } from '#/api/core/product-content';

import { computed, ref, useTemplateRef } from 'vue';

import { IconifyIcon, Plus, Search } from '@vben/icons';

import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  Skeleton,
  Tag,
} from 'ant-design-vue';

import { contentApi } from '#/api/core/product-content';
import { $t } from '#/locales';

import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import { displayTime, useCatalogBrand, useCatalogLoad } from './catalog-state';
import ContentEditorDrawer from './content-editor-drawer.vue';

const editor = useTemplateRef('editor');
const workspace = useCatalogBrand('CatalogProductTemplates', {
  allowAllBrands: true,
});
const brandId = ref<string>();
const brand = computed(
  () =>
    workspace.brands.value?.find((item) => item.id === brandId.value) ??
    workspace.brand.value ??
    workspace.brands.value?.find((item) => item.status === 'active') ??
    workspace.brands.value?.[0],
);
const search = ref('');
const term = ref('');
const page = ref(1);
const size = ref(20);
const data = useCatalogLoad(
  computed(() =>
    brand.value
      ? ([brand.value.id, term.value, page.value, size.value] as const)
      : undefined,
  ),
  ([id, q, current, limit], signal) =>
    contentApi.templates(id, q, current, limit, signal),
);

function changeBrand(value: string) {
  brandId.value = value;
  page.value = 1;
  search.value = '';
  term.value = '';
}

function searchTemplates() {
  page.value = 1;
  term.value = search.value.trim();
}

function open(item?: ProductTemplate) {
  const current = brand.value;
  if (!current) return;
  editor.value?.open({
    brandId: current.id,
    brandCode: current.code,
    brandName: current.internal_name,
    mode: 'template',
    readonly: current.status !== 'active',
    ...(item ? { id: item.id } : {}),
  });
}
</script>

<template>
  <CatalogPage
    :title="$t('content-editor.templateList')"
    :description="$t('content-editor.templateHelp')"
    :brand-options="workspace.brandOptions.value"
    :brand-id="brand?.id"
    :brand-loading="workspace.brandLoading.value"
    :brand-error="workspace.brandError.value"
    :allow-all-brands="true"
    @brand="changeBrand"
    @retry="workspace.reloadBrands"
  >
    <template #actions>
      <Button
        v-if="brand"
        type="primary"
        :disabled="brand.status !== 'active'"
        @click="open()"
      >
        <template #icon><Plus class="size-4" /></template
        >{{ $t('content-editor.newTemplate') }}
      </Button>
    </template>
    <form
      v-if="brand"
      class="mb-4 flex flex-wrap gap-2"
      @submit.prevent="searchTemplates"
    >
      <Input
        v-model:value="search"
        class="!w-64"
        :maxlength="120"
        :placeholder="$t('content-editor.templateName')"
        allow-clear
        @press-enter="searchTemplates"
      >
        <template #prefix
          ><Search class="size-4 text-muted-foreground"
        /></template>
      </Input>
      <Button html-type="submit">{{ $t('catalog.filter') }}</Button>
    </form>
    <Alert
      v-if="data.error.value"
      :message="data.error.value"
      type="error"
      show-icon
    >
      <template #action
        ><Button size="small" @click="data.reload()">{{
          $t('catalog.reload')
        }}</Button></template
      >
    </Alert>
    <Skeleton v-else-if="data.loading.value && !data.data.value" active />
    <Empty
      v-else-if="!data.data.value?.items.length"
      class="rounded-lg border border-border bg-card py-8"
      :description="$t('catalog.noItems')"
    />
    <template v-else>
      <div class="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
        <Card
          v-for="item in data.data.value.items"
          :key="item.id"
          :body-style="{ height: '100%' }"
        >
          <div class="flex h-full flex-col gap-3">
            <div class="flex items-start justify-between gap-2">
              <div
                class="inline-flex size-10 items-center justify-center rounded-lg bg-primary/10 text-primary"
              >
                <IconifyIcon icon="lucide:file-text" class="size-5" />
              </div>
              <Tag color="blue" class="m-0">{{
                $t('content-editor.sourceVersion', { version: item.version })
              }}</Tag>
            </div>
            <h2 class="break-words text-base font-semibold">{{ item.name }}</h2>
            <p
              v-if="item.description"
              class="break-words text-sm text-muted-foreground"
            >
              {{ item.description }}
            </p>
            <div
              class="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3"
            >
              <span class="text-xs text-muted-foreground">{{
                displayTime(item.updated_at)
              }}</span>
              <Button size="small" @click="open(item)">{{
                $t(
                  brand?.status === 'active'
                    ? 'content-editor.editTemplate'
                    : 'catalog.view',
                )
              }}</Button>
            </div>
          </div>
        </Card>
      </div>
      <CatalogPagination
        class="mt-4 rounded-lg border border-border"
        :current="page"
        :page-size="size"
        :total="data.data.value.total"
        @change="
          (current, limit) => {
            page = current;
            size = limit;
          }
        "
      />
    </template>
    <ContentEditorDrawer ref="editor" @saved="data.reload()" />
  </CatalogPage>
</template>
