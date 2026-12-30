<script lang="ts" setup>
import type {
  ScanLayoutSample,
  ScanPageLayout,
  TemplatePreview,
} from '#/api/core/brand-page-template';

import { computed, ref, watch } from 'vue';

import { Maximize, Monitor, Smartphone } from '@vben/icons';

import { useElementSize } from '@vueuse/core';
import { Alert, Button, Modal, Select, Skeleton, Tag } from 'ant-design-vue';

import { brandPageTemplateApi } from '#/api/core/brand-page-template';
import { modelQrApi } from '#/api/core/model-qr';
import { getApiMessage } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import CatalogPicker from '#/views/catalog/catalog-picker.vue';
import {
  contentLanguageLabel,
  contentLanguageOptions,
  scanPreviewLanguageOptions,
} from '#/views/catalog/content-languages';
import { modelLabel } from '#/views/catalog/model-label';

type LayoutSource = { label: string; layout: ScanPageLayout; templateId?: string };
type PreviewSource = LayoutSource | { label: string; revisionId: string };

const props = withDefaults(
  defineProps<{
    active?: PreviewSource;
    brandId: string;
    enabled?: boolean;
    inline?: boolean;
    locales?: string[];
    revisionKey?: number;
    selectedLocale?: string;
    selected: PreviewSource;
  }>(),
  { active: undefined, enabled: true },
);
const emit = defineEmits<{
  close: [];
  sample: [data: ScanLayoutSample | undefined];
    selectLocale: [locale: string | undefined];
}>();

const { allowsPage } = useStaffPermissions();
const canSelectSample = computed(
  () => allowsPage('page.links') && allowsPage('page.models'),
);
const mode = ref<'desktop' | 'mobile'>(props.inline ? 'mobile' : 'desktop');
const enlarged = ref(false);
const modal = computed(() => !props.inline || enlarged.value);
const showActive = ref(false);
const sampleId = ref<string>();
watch(
  () => props.brandId,
  () => {
    sampleId.value = undefined;
  },
);
watch([() => props.brandId, sampleId, canSelectSample], () =>
  emit('sample', undefined),
);
const previewContainer = ref<HTMLElement>();
const frame = ref<HTMLIFrameElement>();
const html = ref('');
const loading = ref(false);
const error = ref('');
const refresh = ref(0);
const ownLocale = ref<string>();
const revisionLocales = ref<string[]>([]);
const languageStatus = ref<
  Pick<TemplatePreview, 'fallback' | 'rendered_locale' | 'requested_locale'>
>();
let scrollTop = 0;
const { height, width } = useElementSize(previewContainer);
const viewport = computed(() => (mode.value === 'mobile' ? 390 : 1440));
const scale = computed(() =>
  Math.min(1, (width.value || viewport.value) / viewport.value),
);

const activeSource = computed(() =>
  props.active?.label === props.selected.label ? undefined : props.active,
);
watch(
  () => props.selected.label,
  () => {
    showActive.value = false;
    ownLocale.value = undefined;
    revisionLocales.value = [];
  },
);
const selectedLocale = computed({
  get: () => (props.inline ? props.selectedLocale : ownLocale.value),
  set(value) {
    if (props.inline) emit('selectLocale', value);
    else ownLocale.value = value;
  },
});
const languageOptions = computed(() =>
  scanPreviewLanguageOptions(
    sampleId.value
      ? contentLanguageOptions.flatMap(({ value }) => (value ? [value] : []))
      : ((!showActive.value ? props.locales : undefined) ?? revisionLocales.value),
  ),
);
const languageNotice = computed(() => {
  const status = languageStatus.value;
  if (!status?.fallback || !status.requested_locale || !status.rendered_locale)
    return '';
  return $t(
    status.fallback === 'original'
      ? 'scan-template.previewOriginal'
      : 'scan-template.previewLocaleFallback',
    {
      actual: contentLanguageLabel(status.rendered_locale),
      requested: contentLanguageLabel(status.requested_locale),
    },
  );
});
watch(showActive, () => {
  revisionLocales.value = [];
  selectedLocale.value = undefined;
});
const previewInput = computed(() =>
  props.enabled
    ? {
        brandId: props.brandId,
        selectedLocale: selectedLocale.value,
        revisionKey: props.revisionKey,
        sampleId: canSelectSample.value
          ? sampleId.value || undefined
          : undefined,
        source: (showActive.value && activeSource.value) || props.selected,
      }
    : undefined,
);
watch(
  [previewInput, refresh],
  ([input], _previous, onCleanup) => {
    loading.value = Boolean(input);
    if (!input) return;
    error.value = '';
    languageStatus.value = undefined;
    const controller = new AbortController();
    const { brandId, sampleId, selectedLocale, source } = input;
    const { signal } = controller;
    const timer = setTimeout(
      async () => {
        try {
          const result =
            'revisionId' in source
              ? await brandPageTemplateApi.previewRevision(
                  brandId,
                  source.revisionId,
                  signal,
                  sampleId,
                  selectedLocale,
                )
              : await brandPageTemplateApi.preview(
                  brandId,
                  source.layout,
                  signal,
                  sampleId,
                  selectedLocale,
                  source.templateId,
                );
          if (signal.aborted) return;
          scrollTop = frame.value?.contentDocument?.defaultView?.scrollY ?? 0;
          html.value = result.html;
          revisionLocales.value = result.locales ?? [];
          languageStatus.value = {
            fallback: result.fallback,
            rendered_locale: result.rendered_locale,
            requested_locale: result.requested_locale,
          };
          emit('sample', result.layout_sample);
        } catch (error_) {
          if (!signal.aborted)
            error.value = getApiMessage(
              error_,
              $t('content-editor.previewFailed'),
            );
        } finally {
          if (!signal.aborted) loading.value = false;
        }
      },
      props.inline && html.value ? 280 : 0,
    );
    onCleanup(() => {
      clearTimeout(timer);
      controller.abort();
    });
  },
  { immediate: true },
);
async function sampleOptions(search: string, signal: AbortSignal) {
  const { items } = await modelQrApi.globalList(
    { brand_id: props.brandId, page: 1, page_size: 50, q: search || undefined },
    signal,
  );
  return [
    { label: $t('scan-template.example'), value: '' },
    ...items.map((sample) => ({
      label: `${modelLabel(sample.model_name, sample.factory_model)} · ${sample.url}`,
      value: sample.id,
    })),
  ];
}

function toggleEnlarged(open: boolean) {
  scrollTop = frame.value?.contentDocument?.defaultView?.scrollY ?? 0;
  enlarged.value = open;
}

function close() {
  if (props.inline) toggleEnlarged(false);
  else emit('close');
}
</script>

<template>
  <component
    :is="modal ? Modal : 'div'"
    :class="modal ? undefined : 'flex min-h-0 flex-1 flex-col'"
    v-bind="
      modal
        ? {
            open: true,
            title: $t('scan-template.preview'),
            bodyStyle: { maxHeight: '78dvh', overflowY: 'auto' },
            width: 'min(1500px, calc(100vw - 32px))',
            centered: true,
          }
        : {}
    "
    @cancel="close"
  >
    <div class="mb-3 flex shrink-0 flex-wrap items-center gap-2">
      <Button
        v-for="device in ['desktop', 'mobile'] as const"
        :key="device"
        :aria-pressed="mode === device"
        :type="mode === device ? 'primary' : 'default'"
        @click="mode = device"
      >
        <template #icon>
          <component
            :is="device === 'desktop' ? Monitor : Smartphone"
            aria-hidden="true"
            class="size-4"
          />
        </template>
        {{ $t(`scan-template.${device}`) }}
      </Button>
      <Button v-if="!modal" @click="toggleEnlarged(true)">
        <template #icon>
          <Maximize class="size-4" aria-hidden="true" />
        </template>
        {{ $t('scan-template.enlargePreview') }}
      </Button>
      <Select
        v-if="languageOptions.length > 1"
        v-model:value="selectedLocale"
        :aria-label="$t('scan-translations.previewLanguage')"
        :options="languageOptions"
        :placeholder="$t('scan-translations.previewLanguage')"
        class="w-44"
        allow-clear
      />
      <div class="flex flex-wrap items-center gap-2 sm:ms-auto">
        <template v-if="activeSource">
          <Button
            :aria-pressed="!showActive"
            :type="showActive ? 'default' : 'primary'"
            @click="showActive = false"
          >
            {{ selected.label }}
          </Button>
          <Button
            :aria-pressed="showActive"
            :type="showActive ? 'primary' : 'default'"
            @click="showActive = true"
          >
            {{ activeSource.label }}
          </Button>
        </template>
        <Tag v-else>{{ selected.label }}</Tag>
      </div>
      <CatalogPicker
        v-if="canSelectSample"
        :value="sampleId || ''"
        :label="$t('scan-template.sample')"
        :load="sampleOptions"
        :dropdown-match-select-width="false"
        :scope="enabled ? brandId : ''"
        class="w-full"
        @update:value="sampleId = $event"
      />
      <Tag v-else>{{ $t('scan-template.example') }}</Tag>
    </div>
    <Alert
      v-if="languageNotice && !error"
      :message="languageNotice"
      class="mb-3 shrink-0"
      type="warning"
      show-icon
    />
    <Alert
      v-if="error"
      :message="error"
      class="mb-3 shrink-0"
      type="error"
      show-icon
    >
      <template #action>
        <Button size="small" @click="refresh++">
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </Alert>
    <div
      ref="previewContainer"
      :aria-busy="loading"
      :class="
        modal
          ? 'h-[62dvh] sm:h-[68dvh]'
          : 'preview-viewport-inline h-[440px] min-h-[260px] max-h-[53dvh]'
      "
      class="relative min-w-0 overflow-hidden rounded border border-border bg-muted/45"
    >
      <iframe
        v-if="html"
        ref="frame"
        :srcdoc="html"
        :title="$t('scan-template.preview')"
        :style="{
          width: `${viewport}px`,
          height: `${height / scale}px`,
          left: `${Math.max(0, (width - viewport * scale) / 2)}px`,
          transform: `scale(${scale})`,
        }"
        class="absolute block origin-top-left border-0"
        referrerpolicy="no-referrer"
        sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-downloads"
        @load="frame?.contentDocument?.defaultView?.scrollTo(0, scrollTop)"
      ></iframe>
      <Skeleton v-else-if="loading" class="p-5" active />
      <div
        v-if="loading && html"
        class="pointer-events-none absolute bottom-2 end-2 rounded bg-background px-2 py-1 text-xs shadow"
        role="status"
      >
        {{ $t('content-editor.previewPending') }}
      </div>
    </div>
    <template v-if="modal" #footer>
      <Button @click="close">{{ $t('catalog.closeDetails') }}</Button>
    </template>
  </component>
</template>
