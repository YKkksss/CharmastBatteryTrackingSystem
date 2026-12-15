<script lang="ts" setup>
import type { ScanLanguageProgress } from '#/api/core/scan-translations';

import { computed } from 'vue';

import { Tag } from 'ant-design-vue';

import { scanTranslationErrorMessage } from '#/api/core/scan-translations';
import { $t } from '#/locales';

import { contentLanguageLabel } from './content-languages';

const props = defineProps<{ progress?: ScanLanguageProgress[] }>();
const summary = computed(() => {
  const rows = props.progress ?? [];
  const ready = rows.filter(
    ({ status }) => status === 'ready' || status === 'source',
  ).length;
  return {
    failed: rows.filter(({ status }) => status === 'failed').length,
    incomplete: rows.length - ready,
    ready,
    total: rows.length,
  };
});
</script>

<template>
  <details
    v-if="progress?.length"
    class="rounded-md border border-border px-3 py-2"
  >
    <summary class="cursor-pointer">
      <span class="font-medium">{{
        $t('scan-translations.reviewProgress')
      }}</span>
      <span class="ms-2 text-sm text-muted-foreground">
        {{ $t('scan-translations.readyCount', summary) }}
        <template v-if="summary.incomplete">
          · {{ $t('scan-translations.incompleteCount', summary) }}
        </template>
        <template v-if="summary.failed">
          · {{ $t('scan-translations.failedCount', summary) }}
        </template>
      </span>
    </summary>
    <ul class="mt-2 grid list-none gap-2 p-0 sm:grid-cols-2 lg:grid-cols-3">
      <li
        v-for="row in progress"
        :key="row.locale"
        class="min-w-0 rounded bg-muted/45 p-2 text-sm"
      >
        <span class="me-2">{{ contentLanguageLabel(row.locale) }}</span>
        <Tag :color="row.status === 'failed' ? 'error' : undefined">
          {{ $t(`scan-translations.status.${row.status}`) }}
        </Tag>
        <span class="whitespace-nowrap tabular-nums"
          >{{ row.done }} / {{ row.total }}</span
        >
        <div v-if="row.error" class="break-words text-xs text-destructive">
          {{ scanTranslationErrorMessage(row.error) }}
        </div>
      </li>
    </ul>
  </details>
</template>
