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
    :auto-size="{ minRows: 1, maxRows: 5 }"
    :value="text"
    class="readonly-value"
    readonly
  />
  <Input
    v-else
    :aria-label="label"
    :title="text"
    :value="text"
    class="readonly-value"
    readonly
  />
</template>

<style scoped>
.readonly-value.ant-input {
  width: 100%;
  min-width: 0;
  background-color: hsl(var(--muted) / 55%);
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
