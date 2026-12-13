<script lang="ts" setup>
import type { ModelQrChange } from '#/api/core/model-qr';

import { Empty, Table } from 'ant-design-vue';

import { $t } from '#/locales';

defineProps<{ changes: ModelQrChange[] }>();
</script>

<template>
  <Empty
    v-if="!changes.length"
    :image="Empty.PRESENTED_IMAGE_SIMPLE"
    :description="$t('model-qr.noFieldChanges')"
  />
  <Table
    v-else
    :columns="[
      {
        title: $t('model-qr.changeSection'),
        dataIndex: 'section',
        width: '18%',
      },
      { title: $t('model-qr.changeField'), dataIndex: 'field', width: '22%' },
      { title: $t('model-qr.beforeChange'), dataIndex: 'before', width: '30%' },
      { title: $t('model-qr.afterChange'), dataIndex: 'after', width: '30%' },
    ]"
    :data-source="changes.map((change, index) => ({ ...change, key: index }))"
    :pagination="{
      hideOnSinglePage: true,
      pageSize: 10,
      showSizeChanger: false,
    }"
    size="small"
  >
    <template #bodyCell="{ column, text }">
      <div
        class="whitespace-pre-wrap break-words"
        :class="{ 'text-muted-foreground': text === null || text === '' }"
      >
        {{
          text === null
            ? $t('model-qr.changeNotDisplayed')
            : text === '' &&
                (column.dataIndex === 'before' || column.dataIndex === 'after')
              ? '—'
              : text
        }}
      </div>
    </template>
  </Table>
</template>
