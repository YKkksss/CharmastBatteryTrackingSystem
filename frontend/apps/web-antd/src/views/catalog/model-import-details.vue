<script lang="ts" setup>
import type { ModelImportInput } from '#/api/core/model-import';
import type {
  ContentLayout,
  CustomValue,
  Labelled,
} from '#/api/core/product-content';

import { computed } from 'vue';

import { useI18n } from '@vben/locales';

import { Tag } from 'ant-design-vue';

import { $t } from '#/locales';

const props = defineProps<{
  item: ModelImportInput;
  layout?: ContentLayout;
}>();

const { locale } = useI18n();

interface ImportedField {
  hidden?: boolean;
  key: string;
  label: string;
  value: string;
}

interface ImportedSection {
  fields: ImportedField[];
  key: string;
  label: string;
}

function fieldLabel(definition: Labelled | undefined, fallback: string) {
  if (!definition) return fallback;
  return locale.value === 'zh-CN' ? definition.zh : definition.en;
}

function customFields(fields: CustomValue[], hidden: boolean): ImportedField[] {
  return fields.map((field) => ({
    hidden: hidden || field.visible === false,
    key: field.id,
    label: field.label,
    value: field.value,
  }));
}

const importedSections = computed(() => {
  const { basic_info: basics, content } = props.item;
  const definitions = new Map(
    props.layout?.sections.map((item) => [item.key, item]),
  );
  const basic: ImportedSection = {
    fields: Object.entries(basics).map(([key, value]) => ({
      hidden: content.basic_hidden?.includes(key) === true,
      key,
      label: $t(`catalog.${key}`),
      value: value ?? '',
    })),
    key: 'basic',
    label: fieldLabel(definitions.get('basic'), $t('model-import.basic')),
  };
  const sections = Object.entries(content.sections ?? {}).map(
    ([key, section]) => {
      const definition = definitions.get(key);
      const hidden = section.visible === false;
      const fields = Object.entries(section.fields ?? {}).map(
        ([fieldKey, field]) => ({
          hidden: hidden || field.visible === false,
          key: fieldKey,
          label: fieldLabel(
            definition?.fields.find((item) => item.key === fieldKey),
            fieldKey,
          ),
          value: field.value,
        }),
      );

      for (const [groupKey, rows] of Object.entries(section.groups ?? {})) {
        const group = definition?.groups.find((item) => item.key === groupKey);
        for (const [index, row] of rows.entries()) {
          for (const [fieldKey, value] of Object.entries(row.values)) {
            fields.push({
              hidden: hidden || row.visible === false,
              key: `${row.id}:${fieldKey}`,
              label: $t('model-import.groupField', {
                field: fieldLabel(
                  group?.fields.find((item) => item.key === fieldKey),
                  fieldKey,
                ),
                group: fieldLabel(group, groupKey),
                row: index + 1,
              }),
              value,
            });
          }
        }
      }

      return {
        fields: [...fields, ...customFields(section.custom ?? [], hidden)],
        key,
        label: section.title || fieldLabel(definition, key),
      };
    },
  );
  const mergedBasics = sections.find((section) => section.key === 'basic');
  if (mergedBasics) basic.fields.push(...mergedBasics.fields);
  const extras = (content.custom_sections ?? []).map((section) => ({
    fields: customFields(section.fields, section.visible === false),
    key: section.id,
    label: section.title,
  }));
  return [
    basic,
    ...sections.filter((section) => section.key !== 'basic'),
    ...extras,
  ]
    .map((section) => ({
      ...section,
      fields: section.fields.filter((field) => field.value.trim()),
    }))
    .filter((section) => section.fields.length);
});
</script>

<template>
  <div class="grid gap-3 text-start">
    <section
      v-for="section in importedSections"
      :key="section.key"
      class="min-w-0 rounded border border-border bg-card p-3"
    >
      <h3 class="mb-2 text-sm font-semibold">{{ section.label }}</h3>
      <dl
        class="m-0 grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]"
      >
        <template v-for="field in section.fields" :key="field.key">
          <dt class="wrap-anywhere text-muted-foreground">
            {{ field.label }}
            <Tag v-if="field.hidden" class="m-0 ms-1">
              {{ $t('model-import.internal') }}
            </Tag>
          </dt>
          <dd class="m-0 whitespace-pre-wrap wrap-anywhere">
            {{ field.value }}
          </dd>
        </template>
      </dl>
    </section>
    <p v-if="!importedSections.length" class="m-0 text-muted-foreground">
      {{ $t('model-import.noContent') }}
    </p>
  </div>
</template>
