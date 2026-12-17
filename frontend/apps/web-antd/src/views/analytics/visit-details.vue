<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { VisitDetail, VisitDetails } from '#/api/core/analytics';

import { computed } from 'vue';

import { Copy } from '@vben/icons';

import { useClipboard, useMediaQuery } from '@vueuse/core';
import { Button, Empty, message, Table, Tag } from 'ant-design-vue';

import { $t } from '#/locales';

import { dimensionLabel, publicVisitUrl, statisticsTime } from './statistics-format';

const props = defineProps<{ data: VisitDetails }>();
const compact = useMediaQuery('(max-width: 980px)');
const clipboard = useClipboard({ legacy: true });
const rows = computed(() =>
  props.data.items.map((item) => ({
    ...item,
    url: publicVisitUrl(item.url),
    time: statisticsTime(item.visited_at),
    region: dimensionLabel('region', item.region),
    language: dimensionLabel('language', item.language),
    browser: dimensionLabel('browser', item.browser),
    device: dimensionLabel('device', item.device),
  })),
);
const columns = computed<TableColumnsType<VisitDetail>>(() =>
  compact.value
    ? [{ key: 'compact' }]
    : [
        { key: 'time', title: $t('analytics.visitedAt'), width: 132 },
        { key: 'ip', title: 'IP', width: 166 },
        { key: 'region', title: $t('analytics.regionLanguage'), width: 155 },
        { key: 'brand', title: $t('analytics.brandSource'), width: 150 },
        { key: 'url', title: $t('analytics.visitUrl') },
        { key: 'browser', title: $t('analytics.browserDevice'), width: 146 },
      ],
);

async function copyLink(url: string) {
  try {
    await clipboard.copy(url);
    if (clipboard.copied.value) message.success($t('analytics.linkCopied'));
    else message.error($t('catalog.routeCopyFailed'));
  } catch {
    message.error($t('catalog.routeCopyFailed'));
  }
}
</script>

<template>
  <Table
    :columns="columns"
    :data-source="rows"
    :pagination="false"
    :scroll="compact ? undefined : { x: 1080 }"
    :show-header="!compact"
    row-key="id"
  >
    <template #emptyText>
      <Empty
        class="py-8"
        :description="$t(data.started_at ? 'analytics.noDetails' : 'analytics.pendingDetails')"
      />
    </template>
    <template #bodyCell="{ column, record }">
      <div v-if="compact" class="mb-2 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <time :datetime="record.visited_at" class="font-medium tabular-nums">{{
            record.time
          }}</time>
          <Tag :color="record.source === 'qr' ? 'blue' : 'default'" class="m-0">
            {{ $t(`analytics.sources.${record.source}`) }}
          </Tag>
        </div>
        <p class="break-all font-mono">IP {{ record.ip }}</p>
        <p class="break-words">{{ record.brand }} · {{ record.region }} · {{ record.language }}</p>
        <p class="text-muted-foreground">{{ record.browser }} · {{ record.device }}</p>
      </div>
      <time v-else-if="column.key === 'time'" :datetime="record.visited_at" class="tabular-nums">
        {{ record.time.slice(0, 10) }}
        <span class="block font-medium">{{ record.time.slice(11) }}</span>
      </time>
      <span v-else-if="column.key === 'ip'" class="break-all font-mono">{{ record.ip }}</span>
      <template v-else-if="column.key === 'region'">
        {{ record.region }}
        <span class="block text-muted-foreground">{{ record.language }}</span>
      </template>
      <template v-else-if="column.key === 'brand'">
        <span class="mb-1 block break-words">{{ record.brand }}</span>
        <Tag :color="record.source === 'qr' ? 'blue' : 'default'">
          {{ $t(`analytics.sources.${record.source}`) }}
        </Tag>
      </template>
      <template v-else-if="column.key === 'browser'">
        {{ record.browser }}
        <span class="block text-muted-foreground">{{ record.device }}</span>
      </template>
      <template v-if="compact || column.key === 'url'">
        <div v-if="record.url" class="flex min-w-0 items-start gap-2">
          <a
            :href="record.url"
            class="min-w-0 break-all text-primary hover:underline"
            rel="noopener noreferrer"
            target="_blank"
            >{{ record.url }}</a
          >
          <Button
            :aria-label="$t('qr.copy')"
            :title="$t('qr.copy')"
            class="shrink-0"
            size="small"
            type="text"
            @click="copyLink(record.url)"
          >
            <template #icon>
              <Copy aria-hidden="true" class="size-4" />
            </template>
          </Button>
        </div>
        <span v-else>{{ $t('analytics.unknown') }}</span>
      </template>
    </template>
  </Table>
</template>
