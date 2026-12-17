<script lang="ts" setup>
import { Pagination } from 'ant-design-vue';

import { $t } from '#/locales';

import { pageSizes } from './catalog-state';

defineProps<{
  current: number;
  pageSize: number;
  total: number;
  sizes?: string[];
}>();
const emit = defineEmits<{ change: [page: number, size: number] }>();
const pageSizeOptions = pageSizes.map(String);
</script>

<template>
  <div
    class="catalog-pagination flex min-h-[60px] items-center justify-end border-t border-border bg-card px-4 py-3"
  >
    <Pagination
      :current="current"
      :page-size="pageSize"
      :page-size-options="sizes ?? pageSizeOptions"
      :show-total="(count) => $t('catalog.resultCount', { total: count })"
      :total="total"
      show-size-changer
      size="default"
      @change="(page, size) => emit('change', Math.max(1, page), size)"
    />
  </div>
</template>

<style scoped>
.catalog-pagination :deep(.ant-pagination) {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  row-gap: 0.5rem;
}

.catalog-pagination :deep(.ant-pagination-total-text) {
  color: hsl(var(--muted-foreground));
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.catalog-pagination :deep(.ant-pagination-item-active) {
  background-color: hsl(var(--primary) / 6%);
}

.catalog-pagination :deep(.ant-pagination-item-disabled) {
  border-color: hsl(var(--border));
}

.catalog-pagination :deep(.ant-pagination-options) {
  margin-inline-start: 0.75rem;
}

.catalog-pagination :deep(.ant-pagination-options-size-changer) {
  min-inline-size: 7rem;
}
</style>
