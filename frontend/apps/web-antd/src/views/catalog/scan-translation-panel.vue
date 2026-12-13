<script lang="ts" setup>
import type {
  ScanLanguageProgress,
  ScanLanguageStatus,
  ScanTranslationTarget,
  ScanTranslations,
} from '#/api/core/scan-translations';

import { computed, ref, shallowRef, watch } from 'vue';

import { Eye, RotateCw, SquarePen } from '@vben/icons';

import {
  Alert,
  Button,
  Input,
  message,
  Modal,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { scanTranslationApi } from '#/api/core/scan-translations';
import { getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useCatalogLoad } from './catalog-state';
import {
  contentLanguageOptions,
  contentLanguageLabel,
} from './content-languages';

const props = defineProps<{
  blocked?: boolean;
  readonly?: boolean;
  target: ScanTranslationTarget;
  version: number;
}>();
const emit = defineEmits<{
  changed: [];
  preview: [locale: string];
  ready: [locales: string[]];
}>();

const target = computed(() => props.target);
const { data, error, loading, reload } = useCatalogLoad(
  target,
  scanTranslationApi.get,
);
const source = ref<string>();
const filter = ref<ScanLanguageStatus>();
const busy = ref(false);
const actionError = ref('');
const dialogError = ref('');
const editing = shallowRef<{
  historical: NonNullable<ScanTranslations['stale_units']>[string];
  language: ScanLanguageProgress;
  origins: NonNullable<ScanTranslations['origins']>[string];
  source: Record<string, string>;
  previous: Record<string, string>;
}>();
const values = ref<Record<string, string>>({});
const retained = ref<string[]>([]);
const search = ref('');
const missingOnly = ref(false);
const category = ref<'content' | 'layout' | 'ui'>();
const categoryOptions = computed(() =>
  ['content', 'layout', 'ui'].map((value) => ({
    label: $t(`scan-translations.category.${value}`),
    value,
  })),
);
const allowSourceSelection = computed(() => 'templateId' in props.target);
const tableColumns = computed(() => [
  { dataIndex: 'locale', title: $t('scan-translations.target') },
  { dataIndex: 'status', title: $t('scan-translations.progress') },
  { dataIndex: 'error', title: $t('scan-translations.reason') },
  { dataIndex: 'actions', title: $t('scan-translations.actions') },
]);
const statusColors: Record<ScanLanguageStatus, string> = {
  failed: 'error',
  missing: 'default',
  partial: 'warning',
  queued: 'processing',
  ready: 'success',
  running: 'processing',
  source: 'blue',
  stale: 'warning',
};
const statusOptions = computed(() =>
  Object.keys(statusColors).map((value) => ({
    label: $t(`scan-translations.status.${value}`),
    value,
  })),
);
const sourceOptions = contentLanguageOptions.map(({ label, value }) => ({
  label,
  value,
}));
const languages = computed(() =>
  filter.value
    ? data.value?.languages.filter((row) => row.status === filter.value)
    : data.value?.languages,
);
const active = computed(() =>
  data.value?.languages.some(({ status }) =>
    ['queued', 'running'].includes(status),
  ),
);
const readyLocales = computed(
  () =>
    data.value?.languages
      .filter(({ status }) => ['ready', 'source'].includes(status))
      .map(({ locale }) => locale) ?? [],
);
const canRetry = computed(() =>
  Boolean(
    data.value &&
    !props.blocked &&
    !props.readonly &&
    !busy.value &&
    !active.value,
  ),
);
const canGenerate = computed(
  () =>
    canRetry.value &&
    (source.value !== data.value?.source_locale ||
      data.value?.languages.some(({ status }) =>
        ['missing', 'partial', 'stale'].includes(status),
      )),
);
const changedValues = computed(() =>
  Object.fromEntries(
    Object.entries(values.value).filter(
      ([key, value]) =>
        value.trim() &&
        (retained.value.includes(key) ||
          value !== (editing.value?.previous[key] ?? '')),
    ),
  ),
);
const clearValue = computed(() =>
  Object.entries(values.value).some(
    ([key, val]) => !val.trim() && editing.value?.previous[key],
  ),
);
const filteredUnits = computed(() => {
  const query = search.value.trim().toLowerCase();
  return Object.entries(editing.value?.source ?? {}).filter(
    ([key, value]) =>
      (!category.value || fieldCategory(key) === category.value) &&
      (!missingOnly.value || !editing.value?.previous[key]) &&
      (!query ||
        `${key} ${value} ${editing.value?.previous[key] ?? ''}`
          .toLowerCase()
          .includes(query)),
  );
});
const dismiss = useDialogDismiss({
  close: () => (editing.value = undefined),
  isBusy: () => busy.value,
  isDirty: () =>
    Boolean(Object.keys(changedValues.value).length || clearValue.value),
});

watch(
  () => data.value?.source_locale,
  (value) => (source.value = value),
);
watch(readyLocales, (locales) => emit('ready', locales), { immediate: true });
watch(active, (running, wasRunning) => {
  if (wasRunning && !running && data.value) emit('changed');
});
watch(() => props.version, reload);
watch([active, loading, error], ([running, pending, issue], _, onCleanup) => {
  if (!running || pending || issue) return;
  const timer = window.setTimeout(reload, 2200);
  onCleanup(() => window.clearTimeout(timer));
});

function fieldCategory(key: string) {
  if (key.startsWith('ui.')) return 'ui';
  if (key.startsWith('layout.')) return 'layout';
  return 'content';
}

function update(result: ScanTranslations) {
  data.value = result;
  emit('changed');
}

async function generate(row?: ScanLanguageProgress) {
  if (row ? !canRetry.value : !canGenerate.value) return;
  busy.value = true;
  actionError.value = '';
  try {
    const sourceLocale = allowSourceSelection.value ? source.value : undefined;
    update(
      await scanTranslationApi.generate(props.target, {
        ...(row
          ? { locales: [row.locale], retry: row.status === 'failed' }
          : {}),
        ...(sourceLocale ? { source_locale: sourceLocale } : {}),
      }),
    );
  } catch (reason) {
    actionError.value = getApiMessage(
      reason,
      $t('scan-translations.startFailed'),
    );
  } finally {
    busy.value = false;
  }
}

function openEditor(language: ScanLanguageProgress) {
  if (!data.value || props.blocked || busy.value) return;
  const previous = data.value.units[language.locale] ?? {};
  editing.value = {
    historical: data.value.stale_units?.[language.locale] ?? {},
    language,
    origins: data.value.origins?.[language.locale] ?? {},
    source: data.value.source_units,
    previous,
  };
  values.value = { ...previous };
  retained.value = [];
  search.value = '';
  missingOnly.value = false;
  category.value = undefined;
  dialogError.value = '';
}

function retain(key: string, text: string) {
  values.value[key] = text;
  if (!retained.value.includes(key)) retained.value.push(key);
}

async function save() {
  const current = editing.value;
  const changes = changedValues.value;
  if (
    !current ||
    !Object.keys(changes).length ||
    clearValue.value ||
    props.blocked ||
    props.readonly ||
    busy.value
  )
    return;
  busy.value = true;
  dialogError.value = '';
  try {
    const expected = Object.fromEntries(
      Object.keys(changes).map((key) => [key, current.source[key] ?? '']),
    );
    const locale = current.language.locale;
    const result = await scanTranslationApi.save(
      props.target,
      locale,
      changes,
      expected,
    );
    update(result);
    if (result.languages.some((row) => row.locale === locale && row.status === 'ready')) {
      emit('preview', locale);
    }
    editing.value = undefined;
    message.success($t('scan-translations.saved'));
  } catch (reason) {
    dialogError.value = getApiMessage(reason, $t('catalog.saveFailed'));
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="min-w-0 space-y-3 pb-4">
    <Alert
      v-if="actionError || error"
      :message="actionError || error"
      show-icon
      type="error"
    >
      <template v-if="error" #action>
        <Button size="small" @click="reload">{{ $t('catalog.reload') }}</Button>
      </template>
    </Alert>
    <Alert
      v-if="blocked"
      :message="$t('scan-translations.saveSource')"
      show-icon
    />
    <Skeleton v-if="loading && !data" active />
    <template v-if="data">
      <div class="flex flex-wrap items-center gap-2">
        <label class="inline-flex flex-wrap items-center gap-2">
          {{ $t('content-editor.sourceLanguage') }}
          <Select
            v-if="allowSourceSelection"
            v-model:value="source"
            :options="sourceOptions"
            :disabled="blocked || readonly || busy || active"
            :aria-label="$t('content-editor.sourceLanguage')"
            class="w-44"
            option-filter-prop="label"
            show-search
          />
          <Tag v-else>{{ contentLanguageLabel(data.source_locale) }}</Tag>
        </label>
        <Button
          v-if="!readonly"
          type="primary"
          :disabled="!canGenerate"
          :loading="busy && !editing"
          @click="generate()"
        >
          {{ $t('scan-translations.generate') }}
        </Button>
        <span class="text-sm text-muted-foreground">
          {{
            $t('scan-translations.readyCount', {
              ready: readyLocales.length,
              total: data.languages.length,
            })
          }}
        </span>
      </div>
      <Select
        v-model:value="filter"
        :aria-label="$t('scan-translations.filter')"
        :options="statusOptions"
        :placeholder="$t('scan-translations.filter')"
        class="w-44"
        allow-clear
      />
      <Table
        :columns="tableColumns"
        :data-source="languages"
        :pagination="{ pageSize: 8, showSizeChanger: false }"
        :scroll="{ x: 590 }"
        row-key="locale"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'locale'">
            {{ contentLanguageLabel(record.locale) }}
          </template>
          <div
            v-else-if="column.dataIndex === 'status'"
            class="flex flex-wrap items-center gap-1"
          >
            <Tag :color="statusColors[record.status as ScanLanguageStatus]">
              {{ $t(`scan-translations.status.${record.status}`) }}
            </Tag>
            <span class="tabular-nums"
              >{{ record.done }} / {{ record.total }}</span
            >
            <span v-if="record.stale" class="text-xs text-muted-foreground">
              {{ $t('scan-translations.staleCount', { count: record.stale }) }}
            </span>
          </div>
          <span
            v-else-if="column.dataIndex === 'error'"
            class="break-words text-sm"
          >
            {{ record.error || '—' }}
          </span>
          <div
            v-else-if="column.dataIndex === 'actions'"
            class="flex flex-wrap gap-1"
          >
            <Button
              v-if="record.status === 'ready' || record.status === 'source'"
              type="link"
              size="small"
              :disabled="blocked"
              @click="emit('preview', record.locale)"
            >
              <template #icon
                ><Eye class="size-4" aria-hidden="true"
              /></template>
              {{ $t('scan-translations.preview') }}
            </Button>
            <Button
              v-if="record.status !== 'source'"
              type="link"
              size="small"
              :disabled="blocked || busy"
              @click="openEditor(record as ScanLanguageProgress)"
            >
              <template #icon
                ><SquarePen class="size-4" aria-hidden="true"
              /></template>
              {{ $t('scan-translations.proofread') }}
            </Button>
            <Button
              v-if="!readonly && record.status === 'failed'"
              type="link"
              size="small"
              :disabled="!canRetry"
              @click="generate(record as ScanLanguageProgress)"
            >
              <template #icon
                ><RotateCw class="size-4" aria-hidden="true"
              /></template>
              {{ $t('scan-translations.retry') }}
            </Button>
          </div>
        </template>
      </Table>
    </template>
    <Modal
      v-if="editing"
      :open="true"
      :title="`${$t('scan-translations.proofread')} · ${contentLanguageLabel(editing.language.locale)}`"
      :z-index="1250"
      :closable="!busy"
      :keyboard="!busy"
      :mask-closable="false"
      width="min(92vw, 940px)"
      @cancel="dismiss"
    >
      <div class="space-y-3">
        <Alert
          v-if="dialogError"
          :message="dialogError"
          type="error"
          show-icon
        />
        <Alert
          v-if="clearValue"
          :message="$t('scan-translations.cannotClear')"
          type="warning"
          show-icon
        />
        <Alert
          v-if="editing.language.status === 'stale'"
          :message="$t('scan-translations.checkUpdatedSource')"
          type="warning"
          show-icon
        />
        <div class="flex flex-wrap items-center gap-2">
          <Input
            v-model:value="search"
            :aria-label="$t('scan-translations.search')"
            :placeholder="$t('scan-translations.search')"
            class="max-w-xs"
            allow-clear
          />
          <Button
            :type="missingOnly ? 'primary' : 'default'"
            :aria-pressed="missingOnly"
            @click="missingOnly = !missingOnly"
          >
            {{ $t('scan-translations.missingOnly') }}
          </Button>
          <Select
            v-model:value="category"
            :aria-label="$t('scan-translations.category.all')"
            :options="categoryOptions"
            :placeholder="$t('scan-translations.category.all')"
            class="w-44"
            allow-clear
          />
        </div>
        <div class="max-h-[56dvh] space-y-3 overflow-y-auto">
          <p
            v-if="!filteredUnits.length"
            class="py-3 text-sm text-muted-foreground"
          >
            {{ $t('scan-translations.noMatches') }}
          </p>
          <div
            v-for="[key, origin] in filteredUnits"
            :key="key"
            class="grid gap-2 rounded-md border border-border p-3 sm:grid-cols-2"
          >
            <div class="min-w-0">
              <p class="mb-1 break-all text-xs text-muted-foreground">
                {{ key }}
              </p>
              <p class="m-0 whitespace-pre-wrap break-words">{{ origin }}</p>
              <div v-if="editing.historical[key]" class="mt-2 text-xs">
                <Tag
                  :color="
                    editing.historical[key]?.origin === 'manual'
                      ? 'warning'
                      : 'default'
                  "
                >
                  {{
                    $t(
                      `scan-translations.past.${editing.historical[key]?.origin}`,
                    )
                  }}
                </Tag>
                <p class="mt-1 whitespace-pre-wrap break-words">
                  {{ editing.historical[key]?.text }}
                </p>
                <Button
                  v-if="!readonly && !editing.origins[key]"
                  type="link"
                  size="small"
                  class="!px-0"
                  :disabled="blocked || busy"
                  @click="retain(key, editing.historical[key]?.text ?? '')"
                >
                  {{ $t('scan-translations.keepTranslation') }}
                </Button>
              </div>
            </div>
            <div class="space-y-2">
              <Tag v-if="editing.origins[key]">
                {{ $t(`scan-translations.origin.${editing.origins[key]}`) }}
              </Tag>
              <Input.TextArea
                v-model:value="values[key]"
                :aria-label="`${$t('scan-translations.translation')} · ${key}`"
                :disabled="blocked || busy"
                :readonly="readonly || editing.origins[key] === 'source'"
                :auto-size="{ minRows: 2, maxRows: 7 }"
              />
            </div>
          </div>
        </div>
      </div>
      <template #footer>
        <Button :disabled="busy" @click="dismiss">{{
          $t('reviews.close')
        }}</Button>
        <Button
          v-if="!readonly"
          :disabled="
            blocked || Boolean(clearValue) || !Object.keys(changedValues).length
          "
          :loading="busy"
          type="primary"
          @click="save"
        >
          {{ $t('scan-translations.save') }}
        </Button>
      </template>
    </Modal>
  </section>
</template>
