<script lang="ts" setup>
import type { BatchBasicInfo } from '#/api/core/catalog';

import { FormItem, Input } from 'ant-design-vue';

import { $t } from '#/locales';

import { basicFields } from './catalog-state';

defineProps<{
  fields?: readonly (keyof BatchBasicInfo)[];
  idPrefix: string;
  placeholders?: BatchBasicInfo;
  values: BatchBasicInfo;
}>();
const emit = defineEmits<{
  change: [field: keyof BatchBasicInfo, value: string];
}>();
</script>

<template>
  <div class="dialog-form-fields sm:grid-cols-2">
    <FormItem
      v-for="field in fields ?? basicFields"
      :key="field"
      :html-for="`${idPrefix}-${field}`"
      :label="$t(`catalog.${field}`)"
    >
      <Input
        :id="`${idPrefix}-${field}`"
        :maxlength="300"
        :placeholder="placeholders?.[field]"
        :value="values[field]"
        @update:value="emit('change', field, $event)"
      />
      <slot name="field-extra" :field="field" />
    </FormItem>
  </div>
</template>
