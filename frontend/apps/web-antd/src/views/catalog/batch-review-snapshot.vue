<script lang="ts" setup>
import type { ReviewSnapshot } from '#/api/core/batch-reviews';

import { computed } from 'vue';

import { Card, Tag } from 'ant-design-vue';

import { attachmentContentUrl } from '#/api/core/files';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { snapshotFields } from './batch-review-diff';

const props = defineProps<{ snapshot: ReviewSnapshot }>();
const { allowsPage } = useStaffPermissions();
const groups = computed(() => {
  const source = { ...props.snapshot, attachments: [], source_data: undefined };
  const fields = snapshotFields(source);
  const grouped = new Map<string, { label: string; value: string }[]>();
  for (const item of fields.values()) {
    const group = grouped.get(item.group) ?? [];
    group.push(item);
    grouped.set(item.group, group);
  }
  return grouped;
});
</script>

<template>
  <div class="grid items-start gap-4 lg:grid-cols-2">
    <Card
      v-for="[title, items] in groups"
      :key="title"
      :title="title"
      size="small"
    >
      <dl class="m-0">
        <div
          v-for="(item, index) in items"
          :key="index"
          class="grid gap-1 border-b border-border py-2 last:border-0 sm:grid-cols-[1fr_2fr]"
        >
          <dt class="text-muted-foreground">{{ item.label }}</dt>
          <dd class="m-0 min-w-0 whitespace-pre-wrap break-words">
            {{ item.value || '—' }}
          </dd>
        </div>
      </dl>
    </Card>
    <Card :title="$t('attachments.title')" size="small">
      <ul
        v-if="snapshot.attachments.length"
        class="m-0 grid list-none gap-3 p-0"
      >
        <li
          v-for="item in snapshot.attachments"
          :key="item.slot_key"
          class="flex items-start justify-between gap-3 rounded-md border border-border p-3"
        >
          <div class="min-w-0 break-words">
            <p class="m-0 font-medium">{{ item.display_name }}</p>
            <p class="m-0 text-xs text-muted-foreground">
              {{
                item.external_url
                  ? $t('files.sourceExternal')
                  : item.version_label || `V${item.version_no}`
              }}
            </p>
            <p v-if="item.description" class="mb-0 mt-2 whitespace-pre-wrap">
              {{ item.description }}
            </p>
          </div>
          <a
            v-if="
              item.available && (allowsPage('page.files') || item.external_url)
            "
            :href="attachmentContentUrl(item)"
            class="shrink-0 text-primary hover:underline"
            rel="noopener noreferrer"
            target="_blank"
            >{{ $t('files.preview') }}</a
          >
          <Tag v-else-if="!item.available" color="red">{{
            $t('attachments.unavailable')
          }}</Tag>
        </li>
      </ul>
      <p v-else class="m-0 text-muted-foreground">
        {{ $t('publication.noVisibleAttachments') }}
      </p>
    </Card>
  </div>
</template>
