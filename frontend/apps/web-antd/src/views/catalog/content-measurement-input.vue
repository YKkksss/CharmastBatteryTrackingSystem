<script lang="ts" setup>
import type { MeasurementValue } from '#/api/core/product-content';

import { Input } from 'ant-design-vue';

import { $t } from '#/locales';

defineProps<{
  id: string;
  value?: MeasurementValue;
}>();
const emit = defineEmits<{ change: [value: MeasurementValue] }>();
</script>

<template>
  <div class="grid grid-cols-2 gap-2">
    <Input
      :id="id"
      :aria-label="$t('content-editor.measurementNumber')"
      :placeholder="$t('content-editor.measurementNumber')"
      :value="value?.number ?? ''"
      :maxlength="40"
      inputmode="decimal"
      @update:value="
        emit('change', { number: $event, unit: value?.unit ?? '' })
      "
    />
    <Input
      :aria-label="$t('content-editor.measurementUnit')"
      :placeholder="$t('content-editor.measurementUnit')"
      :value="value?.unit ?? ''"
      :maxlength="32"
      @update:value="
        emit('change', { number: value?.number ?? '', unit: $event })
      "
    />
  </div>
</template>
