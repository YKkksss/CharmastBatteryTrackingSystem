<script lang="ts" setup>
import type { ScanPageTitles } from '#/api/core/brand-page-template';

import { computed, useId } from 'vue';

import { Button, FormItem, Input, Select } from 'ant-design-vue';

import { $t } from '#/locales';

const props = defineProps<{
  disabled?: boolean;
  inherited?: ScanPageTitles;
  qr?: boolean;
}>();
const titles = defineModel<ScanPageTitles>({ required: true });
const fieldId = useId();
const titleNames = ['h1', 'title'] as const;
const fieldLabels = {
  h1: 'scan-template.h1',
  title: 'scan-template.pageTitle',
};
const variables = [
  'battery_model',
  'factory_model',
  'brand_name',
  'product_name',
  'batch_code',
  'color',
  'manufacture_month',
] as const;
const modelOnlyVariables = variables.slice(0, 4);
const variableOptions = computed(() =>
  (props.qr ? modelOnlyVariables : variables).map((key) => ({
    label: $t('scan-template.titleVariables.' + key),
    value: key,
  })),
);
const maxLength = 120;

function edit(key: keyof ScanPageTitles, text: string) {
  if (props.disabled) return;
  titles.value = { ...titles.value, [key]: text || undefined };
}

function insert(key: keyof ScanPageTitles, variable: unknown) {
  if (!variableOptions.value.some(({ value }) => value === variable)) return;
  const text = titles.value[key] ?? '';
  const separator = text.length && !/\s$/.test(text) ? ' ' : '';
  const next = text + separator + '{{' + variable + '}}';
  if (next.length <= maxLength) edit(key, next);
}

function optionsFor(key: keyof ScanPageTitles) {
  const length = (titles.value[key] ?? '').length;
  return variableOptions.value.map((option) => ({
    ...option,
    disabled: length + option.value.length + (length ? 5 : 4) > maxLength,
  }));
}

function invalidVariable(key: keyof ScanPageTitles) {
  for (const match of (titles.value[key] ?? '').matchAll(/\{\{([^{}]*)\}\}/g)) {
    const variable = match[1]?.trim();
    if (!variables.some((key) => key === variable)) return match[0];
  }
  return '';
}
</script>

<template>
  <div class="grid gap-x-4 sm:grid-cols-2">
    <FormItem
      v-for="key in titleNames"
      :key="key"
      :html-for="fieldId + '-' + key"
      :label="$t(fieldLabels[key])"
      :help="
        invalidVariable(key)
          ? $t('scan-template.unknownTitleVariable', {
              variable: invalidVariable(key),
            })
          : undefined
      "
      :validate-status="invalidVariable(key) ? 'error' : undefined"
    >
      <Input
        :id="fieldId + '-' + key"
        :aria-label="$t(fieldLabels[key])"
        :value="titles[key] ?? ''"
        :placeholder="inherited?.[key]"
        :maxlength="maxLength"
        :disabled="disabled"
        allow-clear
        @update:value="(value: string) => edit(key, value)"
      />
      <div v-if="!disabled" class="mt-2 flex flex-wrap items-center gap-1">
        <Select
          :aria-label="
            $t(fieldLabels[key]) +
            ' · ' +
            $t('scan-template.insertTitleVariable')
          "
          :options="optionsFor(key)"
          :placeholder="$t('scan-template.insertTitleVariable')"
          :value="[]"
          class="min-w-32 flex-1"
          size="small"
          @select="(value: unknown) => insert(key, value)"
        />
        <Button
          v-if="inherited && titles[key]"
          :aria-label="
            $t(fieldLabels[key]) + ' · ' + $t('scan-template.resetTitle')
          "
          size="small"
          type="text"
          @click="edit(key, '')"
        >
          {{ $t('scan-template.resetTitle') }}
        </Button>
      </div>
      <p
        v-if="inherited && !titles[key]"
        class="mb-0 mt-1 break-words text-xs text-muted-foreground"
      >
        {{
          inherited[key]
            ? $t('scan-template.inheritedTitle', { value: inherited[key] })
            : $t('scan-template.defaultTitle')
        }}
      </p>
    </FormItem>
  </div>
</template>
