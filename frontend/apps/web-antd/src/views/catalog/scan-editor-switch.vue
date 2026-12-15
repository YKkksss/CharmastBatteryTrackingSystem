<script setup lang="ts">
import { computed } from 'vue';

import { Segmented } from 'ant-design-vue';

import { $t } from '#/locales';

defineProps<{ label: string }>();
const panel = defineModel<'content' | 'layout'>({ required: true });
const options = computed(() => [
  { label: $t('scan-template.sectionDefaults'), value: 'content' },
  { label: $t('scan-template.pageLayout'), value: 'layout' },
]);
</script>

<template>
  <Segmented
    :aria-label="label"
    :options="options"
    :value="panel"
    @change="panel = $event === 'layout' ? 'layout' : 'content'"
  />
</template>
