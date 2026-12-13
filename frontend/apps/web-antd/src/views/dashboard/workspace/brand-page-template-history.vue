<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { BrandTemplateRevision } from '#/api/core/brand-page-template';

import { computed } from 'vue';

import { Eye, RotateCw, Undo2 } from '@vben/icons';

import { Alert, Button, Empty, Table, Tag } from 'ant-design-vue';

import { brandPageTemplateApi } from '#/api/core/brand-page-template';
import { $t } from '#/locales';
import { displayTime, useCatalogLoad } from '#/views/catalog/catalog-state';

const props = defineProps<{
  approvedRevisionId: null | string;
  brandId: string;
  busy: boolean;
  canRestore: boolean;
  templateId: string;
  version: number;
}>();
const emit = defineEmits<{
  preview: [record: BrandTemplateRevision];
  restore: [record: BrandTemplateRevision];
}>();
const history = useCatalogLoad(
  computed(() => ({
    brandId: props.brandId,
    templateId: props.templateId,
    version: props.version,
  })),
  ({ brandId, templateId }, signal) =>
    brandPageTemplateApi.history(brandId, templateId, signal),
);
const columns = computed<TableColumnsType<BrandTemplateRevision>>(() => [
  { key: 'version', title: $t('scan-template.versionColumn'), width: 110 },
  { key: 'status', title: $t('scan-template.statusColumn'), width: 115 },
  { key: 'submitted', title: $t('scan-template.submittedColumn'), width: 145 },
  { key: 'decided', title: $t('scan-template.decidedColumn'), width: 145 },
  { key: 'effective', title: $t('scan-template.effectiveColumn'), width: 130 },
  { key: 'actions', title: $t('scan-template.actionsColumn'), width: 140 },
]);
const statusColors = {
  approved: 'success',
  pending: 'processing',
  returned: 'warning',
};
</script>

<template>
  <Alert
    v-if="history.error.value"
    type="error"
    :message="history.error.value"
    show-icon
  >
    <template #action>
      <Button size="small" @click="history.reload">
        <template #icon>
          <RotateCw class="size-4" aria-hidden="true" />
        </template>
        {{ $t('page.brand.reload') }}
      </Button>
    </template>
  </Alert>
  <Table
    v-else
    :columns="columns"
    :data-source="history.data.value?.items ?? []"
    :loading="history.loading.value"
    :pagination="{
      defaultPageSize: 10,
      hideOnSinglePage: true,
      showSizeChanger: false,
    }"
    :scroll="{ x: 785 }"
    row-key="id"
    size="small"
  >
    <template #emptyText>
      <Empty
        :image="Empty.PRESENTED_IMAGE_SIMPLE"
        :description="$t('scan-template.noHistory')"
      />
    </template>
    <template #bodyCell="{ column, record }">
      <template v-if="column.key === 'version'">
        <div class="font-medium">
          {{ $t('scan-template.version', { version: record.revision_number }) }}
        </div>
        <div
          v-if="record.restored_from_revision_number != null"
          class="text-xs text-muted-foreground"
          :title="record.restored_by_name || undefined"
        >
          {{
            $t('scan-template.restoredFrom', {
              version: record.restored_from_revision_number,
            })
          }}
        </div>
      </template>
      <template v-else-if="column.key === 'status'">
        <Tag
          :color="statusColors[record.status as keyof typeof statusColors]"
          class="!m-0"
        >
          {{
            $t(
              record.is_active
                ? 'scan-template.currentVersion'
                : `scan-template.revisionStatus.${record.status}`,
            )
          }}
        </Tag>
        <div
          v-if="record.reason"
          class="mt-1 break-words text-xs text-muted-foreground"
        >
          {{ record.reason }}
        </div>
      </template>
      <template v-else-if="column.key === 'submitted'">
        <div class="break-words">{{ record.submitted_by_name || '—' }}</div>
        <time
          :datetime="record.submitted_at"
          class="text-xs text-muted-foreground"
        >
          {{ displayTime(record.submitted_at) }}
        </time>
      </template>
      <template v-else-if="column.key === 'decided'">
        <div class="break-words">{{ record.decided_by_name || '—' }}</div>
        <time
          v-if="record.decided_at"
          :datetime="record.decided_at"
          class="text-xs text-muted-foreground"
        >
          {{ displayTime(record.decided_at) }}
        </time>
      </template>
      <template v-else-if="column.key === 'effective'">
        <time v-if="record.effective_at" :datetime="record.effective_at">
          {{ displayTime(record.effective_at) }}
        </time>
        <span v-else>—</span>
      </template>
      <template v-else-if="column.key === 'actions'">
        <div class="flex flex-col items-start">
          <Button
            :disabled="busy"
            size="small"
            type="link"
            @click="emit('preview', record as BrandTemplateRevision)"
          >
            <template #icon><Eye class="size-4" aria-hidden="true" /></template>
            {{ $t('scan-template.previewAction') }}
          </Button>
          <Button
            v-if="
              canRestore &&
              record.status === 'approved' &&
              !record.is_active &&
              record.id !== approvedRevisionId
            "
            :disabled="busy"
            size="small"
            type="link"
            @click="emit('restore', record as BrandTemplateRevision)"
          >
            <template #icon>
              <Undo2 class="size-4" aria-hidden="true" />
            </template>
            {{ $t('scan-template.restoreDraft') }}
          </Button>
        </div>
      </template>
    </template>
  </Table>
</template>
