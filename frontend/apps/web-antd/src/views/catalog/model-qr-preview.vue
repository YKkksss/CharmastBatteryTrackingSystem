<script lang="ts" setup>
import type { ModelQr } from '#/api/core/model-qr';

import { computed, shallowRef } from 'vue';

import { Download } from '@vben/icons';
import { Alert, Button, Modal } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { $t } from '#/locales';

import { useCatalogLoad } from './catalog-state';

type PreviewQr = Pick<ModelQr, 'id' | 'token' | 'url'> &
  Partial<Pick<ModelQr, 'image_url' | 'published_at'>>;

const selected = shallowRef<{
  brandId: string;
  modelId: string;
  qr: PreviewQr;
}>();
const preview = useCatalogLoad(selected, ({ brandId, modelId, qr }, signal) =>
  modelQrApi.savedPreview(brandId, modelId, qr.id, signal),
);
const image = computed(() => {
  const row = selected.value;
  return (
    row?.qr.image_url ||
    (row && modelQrApi.thumbnail(row.brandId, row.modelId, row.qr.id))
  );
});

function open(brandId: string, modelId: string, qr: PreviewQr) {
  selected.value = { brandId, modelId, qr };
}

function close() {
  selected.value = undefined;
}

defineExpose({ open });
</script>

<template>
  <Modal
    :open="!!selected"
    :title="$t('content-editor.preview')"
    :width="940"
    :z-index="1080"
    centered
    @cancel="close"
  >
    <template v-if="selected">
      <div class="mb-3 flex flex-col items-center gap-3">
        <code class="max-w-full break-all text-center text-xs">{{
          selected.qr.url
        }}</code>
        <img
          v-if="image"
          class="aspect-square h-auto max-w-full bg-white [image-rendering:pixelated]"
          :src="image"
          :alt="$t('qr.previewAlt')"
          width="240"
          height="240"
        />
        <div class="flex max-w-full items-center justify-center gap-2">
          <Button
            v-for="format in ['png', 'svg'] as const"
            :key="format"
            type="link"
            size="small"
            class="!inline-flex !h-8 min-w-0 items-center justify-center gap-1.5 !whitespace-normal !px-1"
            :href="
              modelQrApi.download(
                selected.brandId,
                selected.modelId,
                selected.qr.id,
                format,
              )
            "
            :download="`qr-${selected.qr.token}.${format}`"
          >
            <template #icon><Download class="size-4 shrink-0" /></template>
            {{ $t('model-qr.download', { format: format.toUpperCase() }) }}
          </Button>
          <Button
            v-if="selected.qr.published_at"
            class="!inline-flex !h-8 min-w-0 items-center justify-center !whitespace-normal !px-1"
            type="link"
            size="small"
            :href="selected.qr.url"
            target="_blank"
            rel="noopener noreferrer"
          >
            {{ $t('model-qr.link') }}
          </Button>
        </div>
      </div>
      <Alert
        v-if="preview.error.value"
        class="mb-3"
        :message="preview.error.value"
        type="error"
        show-icon
      />
      <iframe
        v-if="preview.data.value?.html"
        class="h-[52vh] w-full rounded-md border border-border bg-white"
        sandbox=""
        :srcdoc="preview.data.value.html"
        :title="$t('content-editor.preview')"
      ></iframe>
    </template>
    <template #footer>
      <Button @click="close">
        {{ $t('catalog.closeDetails') }}
      </Button>
    </template>
  </Modal>
</template>
