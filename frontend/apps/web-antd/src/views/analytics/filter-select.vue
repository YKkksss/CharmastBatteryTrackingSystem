<script lang="ts" setup>
import type { OptionKind, VisitFilters } from '#/api/core/analytics';

import { computed, ref } from 'vue';

import { Select } from 'ant-design-vue';

import { analyticsApi } from '#/api/core/analytics';
import { $t } from '#/locales';

import { useCatalogLoad, useTableSearch } from '../catalog/catalog-state';
import { regionLabel } from './statistics-format';

const props = defineProps<{
  kind: OptionKind;
  scope: Pick<VisitFilters, 'brand_id' | 'from_date' | 'model_id' | 'to_date'>;
}>();
const value = defineModel<string>('value');
const opened = ref(false);
const text = ref('');
const query = ref('');
const selected = ref<{ label: string; value: string }>();
const parameters = computed(() =>
  opened.value ||
  (props.kind !== 'region' &&
    value.value &&
    selected.value?.value !== value.value)
    ? {
        ...props.scope,
        kind: props.kind,
        q: opened.value ? query.value : (value.value ?? ''),
      }
    : undefined,
);
const result = useCatalogLoad(parameters, analyticsApi.options);
const options = computed(() => {
  const list = result.data.value ?? [];
  if (props.kind === 'region') {
    const codes = new Set(list.map((item) => item.value));
    if (value.value) codes.add(value.value);
    return [...codes].map((code) => ({
      label: regionLabel(code),
      value: code,
    }));
  }
  if (value.value && !list.some((item) => item.value === value.value)) {
    return [
      {
        label:
          selected.value?.value === value.value
            ? selected.value.label
            : value.value,
        value: value.value,
      },
      ...list,
    ];
  }
  return list;
});
const label = computed(() => $t('analytics.dimensions.' + props.kind));
const search = useTableSearch(() => {
  query.value = text.value.trim();
});

function select(next: unknown) {
  selected.value = options.value.find((item) => item.value === next);
}

function searchText(next: string) {
  if (props.kind === 'region') return;
  text.value = next;
  if (next) search.schedule();
  else search.apply();
}

function toggle(next: boolean) {
  opened.value = next;
  if (next) searchText('');
}
</script>

<template>
  <Select
    v-model:value="value"
    :aria-label="label"
    :filter-option="kind === 'region'"
    :loading="result.loading.value"
    :not-found-content="
      result.error.value ? $t('analytics.optionsFailed') : undefined
    "
    :options="options"
    :placeholder="label"
    allow-clear
    option-filter-prop="label"
    show-search
    @dropdown-visible-change="toggle"
    @search="searchText"
    @select="select"
  />
</template>
