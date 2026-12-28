<script lang="ts" setup>
import type { ModelQr, ModelQrOutputSize } from '#/api/core/model-qr';

import { computed, ref, shallowRef } from 'vue';

import { Download } from '@vben/icons';

import { Alert, Button, Modal, Select, Skeleton, Tag } from 'ant-design-vue';

import { modelQrApi, modelQrOutputSizes } from '#/api/core/model-qr';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { displayTime, useCatalogLoad } from './catalog-state';
import { scanPreviewLanguageOptions } from './content-languages';

type PreviewQr = Partial<
    Pick<ModelQr, 'generation_verification' | 'image_url' | 'published_at' | 'qr_name'>
  > &
  Pick<ModelQr, 'id' | 'token' | 'url'>;

const { allows } = useStaffPermissions();
const selected = shallowRef<{
  brandId: string;
  modelId: string;
  qr: PreviewQr;
}>();
const preview = useCatalogLoad(selected, ({ brandId, modelId, qr }, signal) =>
  modelQrApi.savedPreview(brandId, modelId, qr.id, signal),
);
const previewLocale = ref<string>();
const downloadOpen = ref(false);
const downloadFormat = ref<'pdf' | 'png' | 'svg'>('png');
const downloadSize = ref<ModelQrOutputSize>('10');
const languageOptions = computed(() =>
  scanPreviewLanguageOptions(preview.data.value?.locales ?? []),
);
const localized = useCatalogLoad(
  computed(() => selected.value && previewLocale.value
    ? { ...selected.value, locale: previewLocale.value }
    : undefined),
  ({ brandId, modelId, qr, locale }, signal) =>
    modelQrApi.savedPreview(brandId, modelId, qr.id, signal, locale),
);
const previewError = computed(() => preview.error.value || localized.error.value);
const previewHtml = computed(() => localized.data.value?.html ?? preview.data.value?.html);
const verificationKey = computed(() => {
  const row = selected.value;
  return row?.qr.generation_verification === undefined ? row : undefined;
});
const evidence = useCatalogLoad(
  verificationKey,
  ({ brandId, modelId, qr }, signal) =>
    modelQrApi.image(brandId, modelId, qr.id, signal),
);
const image = computed(() => {
  const row = selected.value;
  return (
    row &&
    (row.qr.image_url ||
      evidence.data.value?.image_url ||
      modelQrApi.thumbnail(row.brandId, row.modelId, row.qr.id))
  );
});
const verification = computed(
  () =>
    selected.value?.qr.generation_verification ??
    evidence.data.value?.generation_verification,
);

function open(brandId: string, modelId: string, qr: PreviewQr) {
  previewLocale.value = undefined;
  selected.value = { brandId, modelId, qr };
}

function close() {
  selected.value = undefined;
}

function requestDownload(format: 'pdf' | 'png' | 'svg') {
  downloadFormat.value = format;
  downloadSize.value = '10';
  downloadOpen.value = true;
}

function confirmDownload() {
  const row = selected.value;
  if (!row) return;
  const link = document.createElement('a');
  link.href = modelQrApi.download(
    row.brandId,
    row.modelId,
    row.qr.id,
    downloadFormat.value,
    downloadSize.value,
  );
  link.download = `qr-${row.qr.qr_name || row.qr.id}-${row.qr.token}.${downloadFormat.value}`;
  link.click();
  downloadOpen.value = false;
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
          :alt="$t('model-qr.previewImage')"
          width="240"
          height="240"
        />
        <div
          v-if="verification"
          class="flex flex-wrap items-center justify-center gap-2 text-xs text-muted-foreground"
        >
          <Tag class="m-0" color="success">
            {{ $t('model-qr.generationVerified') }}
          </Tag>
          <time :datetime="verification.verified_at">
            {{ displayTime(verification.verified_at) }}
          </time>
        </div>
        <div class="flex max-w-full items-center justify-center gap-2">
          <template v-if="allows('qr.export.single')">
            <Button
              v-for="format in ['png', 'svg', 'pdf'] as const"
              :key="format"
              type="link"
              size="small"
              class="!inline-flex !h-8 min-w-0 items-center justify-center gap-1.5 !whitespace-normal !px-1"
              @click="requestDownload(format)"
            >
              <template #icon><Download class="size-4 shrink-0" /></template>
              {{ $t('model-qr.download', { format: format.toUpperCase() }) }}
            </Button>
          </template>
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
      <Select
        v-if="languageOptions.length > 1"
        v-model:value="previewLocale"
        :aria-label="$t('scan-translations.previewLanguage')"
        :options="languageOptions"
        :placeholder="$t('scan-translations.previewLanguage')"
        class="mb-3 w-48"
        allow-clear
      />
      <Alert
        v-if="previewError"
        class="mb-3"
        :message="previewError"
        type="error"
        show-icon
      />
      <Skeleton v-else-if="preview.loading.value || localized.loading.value" active />
      <iframe
        v-else-if="previewHtml"
        class="h-[52vh] w-full rounded-md border border-border bg-white"
        sandbox="allow-same-origin"
        :srcdoc="previewHtml"
        :title="$t('content-editor.preview')"
      ></iframe>
    </template>
    <template #footer>
      <Button @click="close">
        {{ $t('catalog.closeDetails') }}
      </Button>
    </template>
  </Modal>
  <Modal
    v-model:open="downloadOpen"
    centered
    :title="$t('model-qr.downloadSizeTitle')"
    :ok-text="$t('model-qr.downloadConfirm')"
    :width="400"
    @ok="confirmDownload"
  >
    <div class="mb-1 text-sm font-medium">{{ $t('model-qr.outputSize') }}</div>
    <Select
      v-model:value="downloadSize"
      class="w-full"
      :options="modelQrOutputSizes.map((item) => ({
        label: $t(`model-qr.qrSizes.${item}`),
        value: item,
      }))"
      :aria-label="$t('model-qr.outputSize')"
    />
    <div class="mt-2 text-xs text-muted-foreground">
      {{ $t('model-qr.outputSizeHint') }}
    </div>
  </Modal>
</template>
