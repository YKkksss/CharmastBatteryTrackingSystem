<script lang="ts" setup>
import { computed } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { ArrowLeft, RotateCw } from '@vben/icons';

import { Alert, Button, Spin } from 'ant-design-vue';

import { requestClient } from '#/api/request';
import { $t } from '#/locales';

import { paramText, useCatalogLoad } from './catalog-state';

const route = useRoute();
const router = useRouter();
const modelKey = computed(() => {
  const brandId = paramText(route.params.brandId);
  const modelId = paramText(route.params.modelId);
  return brandId && modelId ? ([brandId, modelId] as const) : undefined;
});
const { data, error, loading, reload } = useCatalogLoad(
  modelKey,
  ([brandId, modelId], signal) =>
    requestClient.get<{ html: string }>(
      `/brands/${encodeURIComponent(brandId)}/models/${encodeURIComponent(modelId)}/scan-page-preview`,
      { signal },
    ),
);
</script>

<template>
  <main :aria-busy="loading" class="min-h-dvh bg-card">
    <iframe
      v-if="data && !error"
      :srcdoc="data.html"
      :title="$t('content-editor.preview')"
      class="block h-dvh w-full border-0 bg-white"
      referrerpolicy="no-referrer"
      sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-downloads"
    ></iframe>
    <div
      v-else
      class="mx-auto flex min-h-dvh max-w-2xl flex-col items-center justify-center gap-4 px-4"
    >
      <div
        v-if="loading"
        :aria-label="$t('content-editor.preview')"
        role="status"
      >
        <Spin />
      </div>
      <template v-else>
        <Alert
          :message="error || $t('catalog.loadFailed')"
          show-icon
          type="error"
        />
        <div class="flex flex-wrap justify-center gap-2">
          <Button @click="router.push({ name: 'CatalogModelsHome' })">
            <template #icon
              ><ArrowLeft aria-hidden="true" class="size-4"
            /></template>
            {{ $t('catalog.resetSelection') }}
          </Button>
          <Button v-if="modelKey" type="primary" @click="reload">
            <template #icon
              ><RotateCw aria-hidden="true" class="size-4"
            /></template>
            {{ $t('catalog.reload') }}
          </Button>
        </div>
      </template>
    </div>
  </main>
</template>
