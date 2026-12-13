<script setup lang="ts">
import type { ScanTemplateImpactResult } from '#/api/core/brand-page-template';

import { Alert, Button, Skeleton, Table } from 'ant-design-vue';

import { $t } from '#/locales';

defineProps<{
  error: string;
  loading: boolean;
  result?: ScanTemplateImpactResult;
}>();
defineEmits<{ reload: [] }>();
</script>

<template>
  <section class="my-3">
    <h3 class="mb-2 font-semibold">{{ $t('template-impact.title') }}</h3>
    <Skeleton v-if="loading" active :paragraph="{ rows: 2 }" />
    <Alert v-else-if="error" :message="error" type="error" show-icon>
      <template #action>
        <Button size="small" @click="$emit('reload')">
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </Alert>
    <template v-else-if="result?.impact">
      <p class="mb-2 break-words">
        {{ $t(`reviews.templateImpact.${result.impact.affects_future_codes ? 'activate' : result.impact.operation}`, { brand: result.impact.brand_name }) }}
      </p>
      <dl class="mb-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt>{{ $t('catalog.brand') }}</dt>
        <dd class="m-0 break-words">{{ result.impact.brand_name }}</dd>
        <dt>{{ $t('template-impact.models') }}</dt>
        <dd class="m-0">{{ result.impact.models.length }}</dd>
        <dt>{{ $t('template-impact.existingPages') }}</dt>
        <dd class="m-0">{{ result.impact.existing_pages_updated }}</dd>
      </dl>
      <Table
        v-if="result.impact.models.length"
        size="small"
        row-key="id"
        :columns="[{ title: $t('template-impact.model'), dataIndex: 'brand_model' }]"
        :data-source="result.impact.models"
        :pagination="{ pageSize: 5, hideOnSinglePage: true, showSizeChanger: false, size: 'small' }"
      />
    </template>
    <Alert
      v-else-if="result"
      :message="$t('template-impact.legacy')"
      show-icon
      type="info"
    />
  </section>
</template>
