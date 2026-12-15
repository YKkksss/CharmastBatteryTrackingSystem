<script lang="ts" setup>
import type {
  ScanDefaultField,
  ScanSectionDefaults,
} from '#/api/core/brand-page-template';

import { computed, ref } from 'vue';

import { ArrowDown, ArrowUp, Plus, Trash2 } from '@vben/icons';

import { Button, Checkbox, Input } from 'ant-design-vue';

import { $t } from '#/locales';

const props = defineProps<{
  continuation?: boolean;
  disabled?: boolean;
  fields?: { key: string; label: string }[];
  modelValue?: ScanSectionDefaults;
  originalTitle: string;
  section: string;
}>();
const emit = defineEmits<{
  'update:modelValue': [value: ScanSectionDefaults];
}>();
const items = computed(() => props.modelValue?.items ?? []);
const titleInput = ref<string>();
const title = computed(() => {
  if (props.section === 'declaration') return titleInput.value ?? props.originalTitle;
  const stored = props.modelValue?.title;
  return titleInput.value ?? (stored?.trim() ? stored : props.originalTitle);
});

function updateTitle(value: string) {
  titleInput.value = value;
  emit('update:modelValue', { ...props.modelValue, title: value, items: items.value });
}

function updateField(key: string, value: string) {
  if (!props.modelValue) return;
  emit('update:modelValue', {
    ...props.modelValue,
    field_values: { ...props.modelValue.field_values, [key]: value },
  });
}

function updateItems(next: ScanDefaultField[]) {
  emit('update:modelValue', {
    ...props.modelValue,
    items: next,
    title: props.modelValue?.title ?? '',
  });
}

function patchItem(index: number, patch: Partial<ScanDefaultField>) {
  updateItems(
    items.value.map((item, i) => (i === index ? { ...item, ...patch } : item)),
  );
}

function move(index: number, offset: number) {
  const next = [...items.value];
  const [item] = next.splice(index, 1);
  if (!item) return;
  next.splice(index + offset, 0, item);
  updateItems(next);
}

function add() {
  updateItems([
    ...items.value,
    { id: crypto.randomUUID(), label: '', value: '', visible: true },
  ]);
}
</script>

<template>
  <div class="mb-4">
    <label v-if="!continuation" class="mb-2 block" for="default-section-title">
      {{ $t('content-editor.sectionTitle') }}
    </label>
    <Input
      v-if="!continuation"
      id="default-section-title"
      :maxlength="120"
      :value="title"
      :disabled="disabled"
      @blur="titleInput = undefined"
      @update:value="updateTitle"
    />
    <p v-if="section === 'declaration'" class="mb-0 mt-2 text-muted-foreground">
      {{ $t('scan-template.declarationPdf') }}
    </p>
    <div class="mb-1 mt-4 flex items-center justify-between gap-2">
      <h3 class="mb-0 text-sm font-semibold">
        {{ $t('scan-template.defaultFields') }}
      </h3>
      <Button
        size="small"
        :disabled="disabled || items.length >= 40"
        @click="add"
      >
        <template #icon><Plus class="size-4" aria-hidden="true" /></template>
        {{ $t('content-editor.addField') }}
      </Button>
    </div>
    <template v-if="modelValue?.field_values">
      <div v-for="field in fields" :key="field.key" class="grid gap-2 py-2">
        <label :for="`default-${section}-${field.key}`">{{ field.label }}</label>
        <Input.TextArea
          :id="`default-${section}-${field.key}`"
          :value="modelValue.field_values[field.key]"
          :auto-size="{ minRows: 2, maxRows: 7 }"
          :maxlength="6000"
          :disabled="disabled"
          @update:value="updateField(field.key, $event)"
        />
      </div>
    </template>
    <div
      v-for="(item, index) in items"
      :key="item.id"
      class="grid gap-2 border-b border-border py-3"
    >
      <div class="flex items-center justify-between gap-1">
        <Checkbox
          :checked="item.visible"
          :disabled="disabled"
          @update:checked="patchItem(index, { visible: $event })"
        >
          {{ $t('content-editor.visible') }}
        </Checkbox>
        <div class="flex shrink-0 gap-1">
          <Button
            type="text"
            size="small"
            :disabled="disabled || index === 0"
            :aria-label="`${$t('content-editor.moveUp')} · ${item.label || index + 1}`"
            :title="$t('content-editor.moveUp')"
            @click="move(index, -1)"
          >
            <template #icon>
<ArrowUp class="size-4" aria-hidden="true" />
</template>
          </Button>
          <Button
            type="text"
            size="small"
            :disabled="disabled || index === items.length - 1"
            :aria-label="`${$t('content-editor.moveDown')} · ${item.label || index + 1}`"
            :title="$t('content-editor.moveDown')"
            @click="move(index, 1)"
          >
            <template #icon>
<ArrowDown class="size-4" aria-hidden="true" />
</template>
          </Button>
          <Button
            type="text"
            size="small"
            danger
            :disabled="disabled"
            :aria-label="`${$t('content-editor.remove')} · ${item.label || index + 1}`"
            :title="$t('content-editor.remove')"
            @click="updateItems(items.filter((field) => field.id !== item.id))"
          >
            <template #icon>
<Trash2 class="size-4" aria-hidden="true" />
</template>
          </Button>
        </div>
      </div>
      <Input
        :value="item.label"
        :maxlength="120"
        :disabled="disabled"
        :aria-label="`${$t('content-editor.fieldName')} ${index + 1}`"
        :placeholder="$t('content-editor.fieldName')"
        @update:value="patchItem(index, { label: $event })"
      />
      <Input.TextArea
        :value="item.value"
        :maxlength="6000"
        :disabled="disabled"
        :auto-size="{ minRows: 2, maxRows: 7 }"
        :aria-label="`${$t('scan-template.defaultValue')} ${index + 1}`"
        :placeholder="$t('scan-template.defaultValue')"
        @update:value="patchItem(index, { value: $event })"
      />
    </div>
  </div>
</template>
