<script lang="ts" setup>
import { computed, ref } from 'vue';

import { Select } from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { $t } from '#/locales';

import { useCatalogLoad, useTableSearch } from '../catalog/catalog-state';
import { modelLabel } from '../catalog/model-label';

const props = defineProps<{
  disabled?: boolean;
  multiple?: boolean;
  selected?: {
    brand_model: string;
    brand_name?: string;
    factory_model?: string | null;
    id: string;
  }[];
}>();
const value = defineModel<string[]>({ default: () => [] });
const search = ref('');
const query = ref('');
const selectedNames = ref(new Map<string, string>());
const request = useCatalogLoad(query, (q, signal) =>
  catalogApi.allModels({ page: 1, page_size: 50, q }, signal),
);
const { schedule } = useTableSearch(() => (query.value = search.value.trim()));
const options = computed(() => {
  const items = [
    ...(props.selected ?? []),
    ...(request.data.value?.items ?? []),
  ];
  const names = new Map(selectedNames.value);
  for (const item of items) {
    const label = modelLabel(item.brand_model, item.factory_model);
    names.set(item.id, item.brand_name ? `${label} · ${item.brand_name}` : label);
  }
  return Array.from(names, ([value, label]) => ({ label, value }));
});

function searchModels(value: string) {
  search.value = value;
  schedule();
}

function select(option: unknown) {
  const ids =
    typeof option === 'string'
      ? [option]
      : Array.isArray(option)
        ? option.filter((item): item is string => typeof item === 'string')
        : [];
  selectedNames.value = new Map(
    options.value
      .filter((item) => ids.includes(item.value))
      .map((item) => [item.value, item.label]),
  );
  value.value = ids;
}
</script>

<template>
  <Select
    :value="multiple ? value : value[0]"
    :aria-label="$t('files.models')"
    :placeholder="$t('files.models')"
    :mode="multiple ? 'multiple' : undefined"
    :options="options"
    :dropdown-match-select-width="false"
    :filter-option="false"
    :loading="request.loading.value"
    :disabled="disabled"
    :not-found-content="request.error.value || undefined"
    allow-clear
    show-search
    @search="searchModels"
    @update:value="select"
  />
</template>
