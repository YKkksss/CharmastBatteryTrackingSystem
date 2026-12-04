<script lang="ts" setup>
import { computed } from 'vue';

import { Input } from 'ant-design-vue';

const props = defineProps<{
  label: string;
  value: null | number | string | undefined;
}>();

const text = computed(() =>
  props.value === null || props.value === undefined || props.value === ''
    ? '—'
    : String(props.value),
);
const multiline = computed(
  () => /[\r\n]/.test(text.value) || text.value.length > 80,
);
</script>

<template>
  <Input.TextArea
    v-if="multiline"
    :aria-label="label"
    :disabled="true"
    :value="text"
    auto-size
    class="readonly-value"
  />
  <Input
    v-else
    :aria-label="label"
    :disabled="true"
    :title="text"
    :value="text"
    class="readonly-value"
  />
</template>

<style scoped>
.readonly-value.ant-input:disabled {
  width: 100%;
  min-width: 0;
  color: #4b5563;
  -webkit-text-fill-color: #4b5563;
  background-color: #fff;
  cursor: not-allowed;
  opacity: 1;
}
</style>

<style>
.readonly-descriptions .ant-descriptions-view {
  margin-inline: -0.75rem;
}

.readonly-descriptions .ant-descriptions-row > :is(th, td) {
  padding-inline: 0.75rem;
}
</style>
