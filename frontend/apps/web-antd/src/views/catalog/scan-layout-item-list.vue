<script lang="ts" setup>
import type { ScanLayoutItem } from './scan-layout-order';

import { computed } from 'vue';

import { ArrowDown, ArrowUp } from '@vben/icons';

import { Button, Checkbox } from 'ant-design-vue';

import { $t } from '#/locales';

import { moveLayoutItem, orderedLayoutItems } from './scan-layout-order';

const props = defineProps<{
  disabled?: boolean;
  fixedOrder?: boolean;
  hidden?: string[];
  items: ScanLayoutItem[];
  label: string;
  order?: string[];
  required?: string[];
}>();
const emit = defineEmits<{
  'update:hidden': [keys: string[]];
  'update:order': [keys: string[]];
  'update:required': [keys: string[]];
}>();
const displayed = computed(() => orderedLayoutItems(props.items, props.order));

function move(index: number, offset: number) {
  emit(
    'update:order',
    moveLayoutItem(props.order ?? [], displayed.value, index, offset),
  );
}

function setVisible(key: string, visible: boolean) {
  const hidden = new Set(props.hidden);
  if (visible) hidden.delete(key);
  else hidden.add(key);
  emit('update:hidden', [...hidden]);
}

function setRequired(key: string, enabled: boolean) {
  const required = new Set(props.required);
  if (enabled) required.add(key);
  else required.delete(key);
  emit('update:required', [...required]);
}
</script>

<template>
  <div v-if="displayed.length" class="mb-4">
    <h3 class="mb-2 text-sm font-semibold">{{ label }}</h3>
    <ol :aria-label="label" class="grid gap-1">
      <li
        v-for="(item, index) in displayed"
        :key="item.key"
        class="flex min-h-9 items-center justify-between gap-2 rounded border border-border px-2 py-1"
      >
        <Checkbox
          :aria-label="
            $t('content-editor.fieldVisibility', { field: item.label })
          "
          :checked="!hidden?.includes(item.key)"
          :disabled="disabled"
          class="min-w-0 break-words"
          @update:checked="setVisible(item.key, $event)"
        >
          {{ item.label }}
        </Checkbox>
        <div class="flex shrink-0 flex-wrap items-center justify-end gap-1">
          <Checkbox
            v-if="required"
            :aria-label="
              $t('scan-template.fieldRequiredWhenVisible', {
                field: item.label,
              })
            "
            :checked="required.includes(item.key)"
            :disabled="disabled"
            @update:checked="setRequired(item.key, $event)"
          >
            {{ $t('scan-template.requiredWhenVisible') }}
          </Checkbox>
          <Button
            v-if="!fixedOrder"
            size="small"
            type="text"
            :aria-label="`${$t('content-editor.moveUp')} · ${item.label}`"
            :disabled="disabled || index === 0"
            @click="move(index, -1)"
          >
            <template #icon
              ><ArrowUp class="size-4" aria-hidden="true"
            /></template>
          </Button>
          <Button
            v-if="!fixedOrder"
            size="small"
            type="text"
            :aria-label="`${$t('content-editor.moveDown')} · ${item.label}`"
            :disabled="disabled || index === displayed.length - 1"
            @click="move(index, 1)"
          >
            <template #icon
              ><ArrowDown class="size-4" aria-hidden="true"
            /></template>
          </Button>
        </div>
      </li>
    </ol>
  </div>
</template>
