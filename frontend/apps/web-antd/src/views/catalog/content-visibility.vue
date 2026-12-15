<script setup lang="ts">
import { Checkbox, Form } from 'ant-design-vue';

import { $t } from '#/locales';

import { changeHiddenItems } from './scan-layout-order';

const props = defineProps<{
  caption?: string;
  checked?: boolean;
  hidden?: string[];
  itemKey: string;
  label: string;
  section?: boolean;
}>();
const emit = defineEmits<{
  'update:checked': [visible: boolean];
  'update:hidden': [keys: string[]];
}>();

function setVisible(visible: boolean) {
  if (!props.hidden) {
    emit('update:checked', visible);
    return;
  }
  emit('update:hidden', changeHiddenItems(props.hidden, props.itemKey, visible));
}
</script>

<template>
  <div>
    <Form.ItemRest>
      <Checkbox
        :aria-label="$t('content-editor.fieldVisibility', { field: label })"
        :checked="hidden ? !hidden.includes(itemKey) : checked"
        @update:checked="setVisible"
      >
        {{ caption || $t(section ? 'content-editor.visibleSection' : 'content-editor.visible') }}
      </Checkbox>
    </Form.ItemRest>
  </div>
</template>
