<script lang="ts" setup>
import type { ModelQrComparison, ModelQrRelease } from '#/api/core/model-qr';

import { computed, onScopeDispose, ref, shallowRef } from 'vue';

import { History, InspectionPanel } from '@vben/icons';
import { useI18n } from '@vben/locales';

import {
  Alert,
  Button,
  Input,
  Modal,
  Pagination,
  Select,
  Skeleton,
  Space,
} from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { modelQrComparisonLanguageOptions, scanPreviewLanguageOptions } from './content-languages';
import ModelQrChangeList from './model-qr-change-list.vue';
import ScanTranslationReviewStatus from './scan-translation-review-status.vue';

const props = defineProps<{
  brandId: string;
  modelId: string;
  qrId: string;
  reviewing: boolean;
  rollbackAllowed: boolean;
}>();
const emit = defineEmits<{ queued: [] }>();
const { locale } = useI18n();
const mode = ref<'comparison' | 'history' | 'preview'>();
const comparison = shallowRef<ModelQrComparison>();
const preview = shallowRef<{ html: string; locales?: string[]; version: number }>();
const previewTarget = shallowRef<ModelQrRelease>();
const previewLocale = ref<string>();
const previewLanguageOptions = computed(() =>
  mode.value === 'comparison'
    ? modelQrComparisonLanguageOptions(comparison.value?.language_changes ?? [])
    : scanPreviewLanguageOptions(preview.value?.locales ?? []),
);
const history = shallowRef<ModelQrRelease[]>([]);
const active = ref<null | string>(null);
const page = ref(1);
const total = ref(0);
const loading = ref(false);
const rollbackTarget = shallowRef<ModelQrRelease>();
const reason = ref('');
const key = ref('');
const processing = ref(false);
const error = ref('');
let request: AbortController | undefined;

onScopeDispose(() => request?.abort());

function close() {
  if (processing.value) return;
  request?.abort();
  mode.value = undefined;
  rollbackTarget.value = undefined;
}

async function load(nextMode: 'comparison' | 'history', nextPage = 1, language?: string) {
  const changingLanguage = nextMode === 'comparison' && mode.value === nextMode;
  request?.abort();
  const controller = new AbortController();
  request = controller;
  mode.value = nextMode;
  loading.value = true;
  error.value = '';
  if (!changingLanguage) comparison.value = undefined;
  previewLocale.value = language;
  preview.value = undefined;
  rollbackTarget.value = undefined;
  try {
    if (nextMode === 'comparison') {
      comparison.value = await modelQrApi.reviewComparison(
        props.brandId,
        props.modelId,
        props.qrId,
        controller.signal,
        language,
      );
    } else {
      const list = await modelQrApi.history(
        props.brandId,
        props.modelId,
        props.qrId,
        nextPage,
        controller.signal,
      );
      history.value = list.items;
      active.value = list.active_release_id;
      total.value = list.total;
      page.value = nextPage;
    }
  } catch (failure) {
    if (!controller.signal.aborted)
      error.value = getApiMessage(failure, $t('catalog.loadFailed'));
  } finally {
    if (request === controller) loading.value = false;
  }
}

async function previewRelease(release: ModelQrRelease, language?: string) {
  request?.abort();
  const controller = new AbortController();
  request = controller;
  mode.value = 'preview';
  if (previewTarget.value?.id !== release.id) preview.value = undefined;
  previewTarget.value = release;
  previewLocale.value = language;
  loading.value = true;
  error.value = '';
  try {
    preview.value = await modelQrApi.releasePreview(
      props.brandId,
      props.modelId,
      props.qrId,
      release.id,
      controller.signal,
      language,
    );
  } catch (failure) {
    if (!controller.signal.aborted)
      error.value = getApiMessage(failure, $t('catalog.loadFailed'));
  } finally {
    if (request === controller) loading.value = false;
  }
}

function selectPreviewLocale(value?: string) {
  if (mode.value === 'comparison') void load('comparison', 1, value);
  else if (previewTarget.value) void previewRelease(previewTarget.value, value);
}

function selectRollback(release: ModelQrRelease) {
  rollbackTarget.value = release;
  reason.value = '';
  error.value = '';
  key.value = crypto.randomUUID();
}

async function rollback() {
  const target = rollbackTarget.value;
  if (!target || !active.value || !reason.value.trim() || processing.value)
    return;
  processing.value = true;
  error.value = '';
  try {
    await modelQrApi.rollback(
      props.brandId,
      props.modelId,
      props.qrId,
      target.id,
      active.value,
      reason.value.trim(),
      key.value,
    );
    emit('queued');
    processing.value = false;
    close();
  } catch (failure) {
    error.value = getApiMessage(failure, $t('catalog.saveFailed'));
  } finally {
    processing.value = false;
  }
}
</script>

<template>
  <Button v-if="reviewing" style="--tool-color: var(--comparison)" @click="load('comparison')">
    <template #icon><InspectionPanel aria-hidden="true" class="size-4" /></template>
    {{ $t('scan-template.compareRelease') }}
  </Button>
  <Button style="--tool-color: var(--history)" @click="load('history')">
    <template #icon><History aria-hidden="true" class="size-4" /></template>
    {{ $t('scan-template.publicationHistory') }}
  </Button>
  <Modal
    :open="!!mode"
    :width="
      mode === 'comparison'
        ? 'min(96vw, 1320px)'
        : mode === 'preview'
          ? 'min(96vw, 1050px)'
          : 640
    "
    :title="
      $t(
        mode === 'comparison'
          ? 'scan-template.compareRelease'
          : 'scan-template.publicationHistory',
      )
    "
    :footer="null"
    @cancel="close"
  >
    <div class="dialog-form-section grid gap-3">
      <Alert v-if="error" :message="error" type="error" show-icon>
        <template v-if="mode === 'comparison'" #action>
          <Button size="small" @click="load('comparison', 1, previewLocale)">
            {{ $t('catalog.reload') }}
          </Button>
        </template>
      </Alert>
      <div v-if="mode === 'preview'" class="flex items-center gap-3">
        <Button size="small" @click="load('history', page)">
{{
          $t('scan-template.publicationHistory')
        }}
</Button>
        <span v-if="preview">V{{ preview.version }}</span>
      </div>
      <Select
        v-if="mode === 'comparison' ? previewLanguageOptions.length : mode === 'preview' && previewLanguageOptions.length > 1"
        :value="previewLocale ?? (mode === 'comparison' ? comparison?.locale : undefined)"
        :aria-label="$t('scan-translations.previewLanguage')"
        :disabled="loading"
        :options="previewLanguageOptions"
        :placeholder="$t('scan-translations.previewLanguage')"
        class="w-64 max-w-full"
        :allow-clear="mode === 'preview'"
        @update:value="selectPreviewLocale(typeof $event === 'string' ? $event : undefined)"
      />
      <Skeleton v-if="loading" active />
      <iframe
        v-else-if="mode === 'preview' && preview && !error"
        :srcdoc="preview.html"
        :title="$t('publication.preview')"
        sandbox="allow-same-origin"
        class="h-[65vh] w-full rounded border border-border"
      ></iframe>
      <div
        v-else-if="mode === 'comparison' && comparison && !error"
        class="grid gap-3 sm:grid-cols-2"
      >
        <section class="min-w-0 sm:col-span-2">
          <ScanTranslationReviewStatus :progress="comparison.translation_progress" />
          <h3>{{ $t('model-qr.fieldChanges') }}</h3>
          <ModelQrChangeList :changes="comparison.changes" />
        </section>
        <section class="min-w-0">
          <h3>
            {{ $t('scan-template.currentRelease')
            }}<template v-if="comparison.current_version">
              · V{{ comparison.current_version }}
</template>
          </h3>
          <iframe
            v-if="comparison.current_html"
            :srcdoc="comparison.current_html"
            :title="$t('scan-template.currentRelease')"
            sandbox="allow-same-origin"
            class="h-[65vh] w-full rounded border border-border"
          ></iframe>
          <p v-else>
            {{ $t(comparison.current_version === null ? 'scan-template.noRelease' : 'model-qr.languageUnavailable') }}
          </p>
        </section>
        <section class="min-w-0">
          <h3>
            {{ $t('scan-template.reviewRelease') }} · V{{
              comparison.proposed_version
            }}
          </h3>
          <iframe
            v-if="comparison.proposed_html"
            :srcdoc="comparison.proposed_html"
            :title="$t('scan-template.reviewRelease')"
            sandbox="allow-same-origin"
            class="h-[65vh] w-full rounded border border-border"
          ></iframe>
          <p v-else>{{ $t('model-qr.languageUnavailable') }}</p>
        </section>
      </div>
      <template v-else-if="mode === 'history' && (!error || history.length)">
        <p v-if="!history.length">{{ $t('scan-template.noRelease') }}</p>
        <ul v-else class="m-0 grid list-none gap-2 p-0">
          <li
            v-for="item in history"
            :key="item.id"
            class="flex items-center justify-between gap-2 rounded border border-border p-2"
          >
            <span>V{{ item.version }} ·
              {{ new Date(item.published_at).toLocaleString(locale)
              }}<template v-if="item.active">
                · {{ $t('scan-template.currentRelease') }}</template></span>
            <Space wrap>
              <Button
                size="small"
                :disabled="processing"
                @click="previewRelease(item)"
                >
{{ $t('publication.preview') }}
</Button>
              <Button
                v-if="rollbackAllowed && active && !item.active"
                size="small"
                :disabled="processing"
                @click="selectRollback(item)"
              >
                {{ $t('reviews.rollback') }}
              </Button>
            </Space>
          </li>
        </ul>
        <Pagination
          v-if="total > 10"
          :current="page"
          :page-size="10"
          :total="total"
          :show-size-changer="false"
          @change="load('history', $event)"
        />
        <template v-if="rollbackTarget">
          <label for="model-qr-rollback-reason">{{ $t('reviews.rollbackReason') }} · V{{
              rollbackTarget.version
            }}</label>
          <Input.TextArea
            id="model-qr-rollback-reason"
            v-model:value="reason"
            :maxlength="500"
            :disabled="processing"
          />
          <Space class="justify-end">
            <Button
              :disabled="processing"
              @click="rollbackTarget = undefined"
              >
{{ $t('catalog.cancel') }}
</Button>
            <Button
              type="primary"
              :loading="processing"
              :disabled="!reason.trim()"
              @click="rollback"
              >
{{ $t('reviews.rollback') }}
</Button>
          </Space>
        </template>
      </template>
    </div>
  </Modal>
</template>
