<script lang="ts" setup>
import type { BatchAttachment } from '#/api/core/files';
import type { ModelImportPreviewRow } from '#/api/core/model-import';
import type {
  ContentLayout,
  CustomValue,
  Labelled,
} from '#/api/core/product-content';

import { computed } from 'vue';

import { useI18n } from '@vben/locales';

import { Tag } from 'ant-design-vue';

import { $t } from '#/locales';

import {
  belongsToContentRole,
  contentAttachmentRole,
} from './content-attachment-role';

const props = defineProps<{
  item: ModelImportPreviewRow;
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

function customFieldText({ value }: CustomValue) {
  if (typeof value === 'string') return value;
  if ('number' in value) return [value.number, value.unit].join(' ').trim();
  if ('slot_key' in value) {
    return (
      props.item.attachments?.find(
        ({ slot_key }) => slot_key === value.slot_key,
      )?.display_name ?? ''
    );
  }
  if ('items' in value) return value.items.map((item) => item.value).join('\n');
  return [
    value.columns.map(({ label }) => label),
    ...value.rows.map(({ values }) =>
      value.columns.map(({ id }) => values[id]),
    ),
  ]
    .map((cells) => cells.join(' · '))
    .join('\n');
}

function customFields(fields: CustomValue[], hidden: boolean): ImportedField[] {
  return fields.map((field) => ({
    hidden: hidden || field.visible === false,
    key: field.id,
    label: field.label,
    value: customFieldText(field),
  }));
}

const importedSections = computed(() => {
  const { basic_info: basics, content } = props.item;
  const definitions = new Map(
    props.layout?.sections.map((item) => [item.key, item]),
  );
  const basic: ImportedSection = {
    fields: Object.entries(basics).map(([key, value]) => ({
      hidden:
        content.sections?.basic?.visible === false ||
        content.removed_sections?.includes('basic') === true ||
        content.basic_hidden?.includes(key) === true,
      key,
      label: $t(`catalog.${key}`),
      value: value ?? '',
    })),
    key: 'basic',
    label:
      content.sections?.basic?.title ||
      fieldLabel(definitions.get('basic'), $t('model-import.basic')),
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
  const order = new Map(
    (content.order ?? []).map((key, index) => [key, index]),
  );
  return [
    basic,
    ...sections.filter((section) => section.key !== 'basic'),
    ...extras,
  ]
    .sort(
      (first, second) =>
        (order.get(first.key) ?? order.size) -
        (order.get(second.key) ?? order.size),
    )
    .map((section) => ({
      ...section,
      fields: section.fields.filter((field) => field.value.trim()),
    }))
    .filter((section) => section.fields.length);
});

function attachmentHidden(item: BatchAttachment) {
  if (!item.visible) return true;
  const section = Object.entries(contentAttachmentRole).find(
    ([, role]) => role && belongsToContentRole(item, role),
  )?.[0];
  const { content } = props.item;
  return (
    section !== undefined &&
    (content.sections?.[section]?.visible === false ||
      content.removed_sections?.includes(section) === true)
  );
}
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
    <section
      v-if="item.attachments?.length"
      class="min-w-0 rounded border border-border bg-card p-3"
    >
      <h3 class="mb-2 text-sm font-semibold">
        {{ $t('content-editor.attachments') }}
      </h3>
      <ul class="m-0 grid list-none gap-2 p-0">
        <li
          v-for="attachment in item.attachments"
          :key="attachment.slot_key"
          class="flex flex-wrap items-center gap-2 wrap-anywhere"
        >
          <span>{{
            attachment.display_name || attachment.original_filename
          }}</span>
          <Tag class="m-0">
            {{ attachment.version_label || `V${attachment.version_no}` }}
          </Tag>
          <Tag v-if="attachmentHidden(attachment)" class="m-0">
            {{ $t('content-editor.hidden') }}
          </Tag>
          <Tag v-if="!attachment.available" class="m-0">
            {{ $t('attachments.unavailable') }}
          </Tag>
        </li>
      </ul>
    </section>
    <p
      v-if="!importedSections.length && !item.attachments?.length"
      class="m-0 text-muted-foreground"
    >
      {{ $t('model-import.noContent') }}
    </p>
  </div>
</template>
