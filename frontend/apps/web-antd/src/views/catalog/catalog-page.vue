<script setup lang="ts">
import { RotateCw } from '@vben/icons';
import { Alert, Button, Select, Skeleton } from 'ant-design-vue';

import StaffPage from '#/components/staff-page.vue';
import { $t } from '#/locales';

defineProps<{
  allowAllBrands?: boolean;
  brandError: string;
  brandId?: string | undefined;
  brandLoading: boolean;
  brandOptions?: { label: string; value: string }[];
  description: string;
  title: string;
}>();

const emit = defineEmits<{ brand: [id: string]; retry: [] }>();

function selectBrand(value: unknown) {
  if (typeof value === 'string') emit('brand', value);
}
</script>

<template>
  <StaffPage>
    <div class="min-w-0">
      <slot name="back"></slot>
      <header class="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div class="min-w-0">
          <h1 class="break-words text-[26px] font-semibold leading-tight">
            {{ title }}
          </h1>
          <p class="mt-2 text-sm text-muted-foreground">{{ description }}</p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <Select
            v-if="brandOptions?.length"
            class="w-36"
            :aria-label="$t('catalog.brand')"
            :options="brandOptions"
            :placeholder="$t('catalog.brand')"
            :value="brandId"
            option-filter-prop="label"
            show-search
            @change="selectBrand"
          />
          <slot name="actions"></slot>
        </div>
      </header>
      <Skeleton v-if="brandLoading" active />
      <Alert
        v-else-if="brandError"
        :message="brandError"
        show-icon
        type="error"
      >
        <template #action>
          <Button size="small" @click="emit('retry')"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          >
        </template>
      </Alert>
      <slot v-else-if="brandId || allowAllBrands"></slot>
    </div>
  </StaffPage>
</template>

<style scoped>
:deep(.catalog-table .ant-table-thead > tr > th) {
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  font-weight: 500;
}

:deep(.catalog-table .ant-table-tbody > tr:nth-child(even) > td) {
  background: hsl(var(--muted) / 45%);
}

:deep(.catalog-table .ant-table-cell) {
  overflow-wrap: anywhere;
}
</style>
