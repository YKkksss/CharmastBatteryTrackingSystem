<script lang="ts" setup>
import type { ModelQrReview } from '#/api/core/model-qr-reviews';

import { Button, Empty, Table, Tag } from 'ant-design-vue';

import { $t } from '#/locales';

import { displayTime } from './catalog-state';

defineProps<{
  administrator: boolean;
  items: ModelQrReview[];
  loading: boolean;
}>();

const emit = defineEmits<{ view: [review: ModelQrReview] }>();
const colors = {
  approved: 'success',
  pending: 'processing',
  returned: 'warning',
};
</script>

<template>
  <Table
    :data-source="items"
    :loading="loading"
    :pagination="false"
    :scroll="{ x: 950 }"
    row-key="id"
    size="middle"
  >
    <template #emptyText>
      <Empty :description="$t('reviews.empty')" />
    </template>
    <Table.Column key="qr" :title="$t('catalog.brandModel')">
      <template #default="{ record }">
        <div class="font-medium">{{ record.model_name }}</div>
        <div class="break-all">{{ record.qr_name }}</div>
        <div class="text-xs text-muted-foreground">
          {{ record.brand_name }} · {{ record.token.slice(0, 8) }}
        </div>
      </template>
    </Table.Column>
    <Table.Column key="kind" :title="$t('reviews.kind')">
      <template #default="{ record }">
        {{ $t(`reviews.modelQrOperation.${record.review_kind}`) }}
      </template>
    </Table.Column>
    <Table.Column
      key="submitter"
      :title="$t('reviews.submittedBy')"
      data-index="submitted_name"
    />
    <Table.Column key="submittedAt" :title="$t('reviews.submittedAt')">
      <template #default="{ record }">
{{
        displayTime(record.submitted_at)
      }}
</template>
    </Table.Column>
    <Table.Column key="status" :title="$t('reviews.reviewStatus')">
      <template #default="{ record }">
        <Tag :color="colors[(record as ModelQrReview).status]">
          {{ $t(`reviews.${record.status}`) }}
        </Tag>
        <div
          v-if="administrator && record.status === 'pending'"
          class="mt-1 text-xs text-muted-foreground"
        >
          {{
            $t(
              record.can_decide ? 'reviews.canDecide' : 'reviews.cannotProcess',
            )
          }}
        </div>
      </template>
    </Table.Column>
    <Table.Column key="publication" :title="$t('reviews.publicationStatus')">
      <template #default="{ record }">
        {{
          record.publication_status
            ? $t(`reviews.${record.publication_status}`)
            : '—'
        }}
      </template>
    </Table.Column>
    <Table.Column key="action" :title="$t('reviews.actions')">
      <template #default="{ record }">
        <Button type="link" class="px-0" @click="emit('view', record)">
          {{ $t('catalog.view') }}
        </Button>
      </template>
    </Table.Column>
  </Table>
</template>
