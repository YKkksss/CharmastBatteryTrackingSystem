<script lang="ts" setup>
import { Pagination } from 'ant-design-vue';

import { $t } from '#/locales';

import { pageSizes } from './catalog-state';

defineProps<{ current: number; pageSize: number; total: number }>();
const emit = defineEmits<{ change: [page: number, size: number] }>();
</script>

<template>
  <div
    class="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-2.5"
  >
    <span class="text-sm text-muted-foreground">{{
      $t('catalog.resultCount', { total })
    }}</span>
    <Pagination
      :current="current"
      :page-size="pageSize"
      :page-size-options="pageSizes"
      :total="total"
      show-size-changer
      size="small"
      @change="(page, size) => emit('change', page, size)"
    />
  </div>
</template>
