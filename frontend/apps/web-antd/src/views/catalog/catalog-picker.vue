<script lang="ts" setup>
import { computed, ref, watch } from 'vue';

import { watchDebounced } from '@vueuse/core';
import { Select } from 'ant-design-vue';

import { $t } from '#/locales';

import { useCatalogLoad } from './catalog-state';

interface Option {
  label: string;
  value: string;
}

const props = defineProps<{
  disabled?: boolean | undefined;
  initial?: Option | undefined;
  label: string;
  load: (search: string, signal: AbortSignal) => Promise<Option[]>;
  scope: string;
  value?: string | undefined;
}>();

const emit = defineEmits<{ 'update:value': [value: string | undefined] }>();
const search = ref('');
const term = ref('');
const chosen = ref<Option>();

watchDebounced(search, (value) => (term.value = value.trim().slice(0, 120)), {
  debounce: 250,
});
const key = computed(() =>
  !props.scope || props.disabled
    ? undefined
    : ([props.scope, term.value] as const),
);
const { data, error, loading } = useCatalogLoad(key, ([, query], signal) =>
  props.load(query, signal),
);

watch(
  () => props.scope,
  () => {
    search.value = '';
    term.value = '';
    chosen.value = props.initial;
  },
  { immediate: true },
);

watch(
  () => props.initial,
  (initial) => {
    if (initial?.value === props.value && initial) chosen.value = initial;
  },
);

const options = computed(() => {
  const values = data.value ?? [];
  const selection = chosen.value;
  return selection?.value === props.value &&
    !values.some((value) => value.value === selection?.value) &&
    selection
    ? [selection, ...values]
    : values;
});

function change(value: unknown) {
  const selected = typeof value === 'string' ? value : undefined;
  chosen.value = options.value.find((option) => option.value === selected);
  emit('update:value', selected);
}
</script>

<template>
  <Select
    :aria-label="label"
    :disabled="disabled"
    :filter-option="false"
    :loading="loading"
    :not-found-content="error || $t('catalog.noOptions')"
    :options="options"
    :placeholder="label"
    :value="value"
    allow-clear
    show-search
    @change="change"
    @search="search = $event"
  />
</template>
