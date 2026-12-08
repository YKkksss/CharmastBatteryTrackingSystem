<script lang="ts" setup>
import { computed, ref, watch } from 'vue';

import { Button, Input, Select } from 'ant-design-vue';

import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { variantOptions } from './catalog-choices';
import { useCatalogLoad, useTableSearch } from './catalog-state';

const props = defineProps<{
  brandId: string;
  disabled?: boolean;
  modelId?: string;
  initial?: { label: string; value: string }[];
}>();

const selected = defineModel<string[]>('selected', { required: true });
const added = defineModel<string[]>('added', { required: true });
const { allows } = useStaffPermissions();
const search = ref('');
const term = ref('');
const colorName = ref('');
const known = ref(new Map<string, string>());
const { schedule } = useTableSearch(() => {
  term.value = search.value.trim();
});
const key = computed(() =>
  props.brandId && props.modelId
    ? ([props.brandId, props.modelId, term.value] as const)
    : undefined,
);
const { data, loading } = useCatalogLoad(key, ([brand, model, query], signal) =>
  variantOptions(brand, model, query, signal),
);
watch(
  () => [props.brandId, props.modelId],
  () => {
    known.value.clear();
    search.value = '';
    term.value = '';
    colorName.value = '';
  },
);
watch(
  [data, () => props.initial],
  ([options, initial]) => {
    for (const item of [...(initial ?? []), ...(options ?? [])]) {
      known.value.set(item.value, item.label);
    }
  },
  { immediate: true },
);
const options = computed(() => {
  const result = new Map(
    (data.value ?? []).map(({ value, label }) => [value, label]),
  );
  for (const id of selected.value) result.set(id, known.value.get(id) ?? id);
  for (const name of added.value) result.set(`new:${name}`, name);
  return [...result].map(([value, label]) => ({ label, value }));
});
const values = computed(() => [
  ...selected.value,
  ...added.value.map((name) => `new:${name}`),
]);
const disabled = computed(() => props.disabled || !props.modelId);

function searchColors(value: string) {
  search.value = value;
  schedule();
}

function changeColors(value: unknown) {
  if (!Array.isArray(value)) return;
  const ids = value.filter((id): id is string => typeof id === 'string');
  selected.value = ids.filter((id) => !id.startsWith('new:'));
  added.value = ids.flatMap((id) =>
    id.startsWith('new:') ? [id.slice(4)] : [],
  );
}

function addColor() {
  const name = colorName.value.trim();
  if (
    disabled.value ||
    !allows('variant.create') ||
    !name ||
    /[\p{Cc}\p{Cf}]/u.test(name)
  )
    return;
  const normalized = name.normalize('NFKC').toLowerCase();
  const existing = [...known.value].find(
    ([, label]) => label.normalize('NFKC').toLowerCase() === normalized,
  );
  if (existing) {
    if (!selected.value.includes(existing[0])) {
      selected.value = [...selected.value, existing[0]];
    }
  } else if (
    !added.value.some(
      (label) => label.normalize('NFKC').toLowerCase() === normalized,
    )
  ) {
    added.value = [...added.value, name];
  }
  colorName.value = '';
}
</script>

<template>
  <Select
    :aria-label="$t('catalog.actualColor')"
    :disabled="disabled"
    :filter-option="false"
    :loading="loading"
    :options="options"
    :placeholder="$t('catalog.batchColorOptional')"
    :value="values"
    allow-clear
    class="w-full"
    mode="multiple"
    @search="searchColors"
    @update:value="changeColors"
  />
  <div v-if="allows('variant.create')" class="mt-2 flex gap-2">
    <Input
      v-model:value="colorName"
      :aria-label="$t('catalog.colorName')"
      :disabled="disabled"
      :maxlength="120"
      :placeholder="$t('catalog.colorName')"
      @press-enter.prevent="addColor"
    />
    <Button :disabled="disabled || !colorName.trim()" @click="addColor">
      {{ $t('catalog.addColor') }}
    </Button>
  </div>
</template>
