<script lang="ts" setup>
import type { ScanPageLayoutSection } from './scan-page-layout-options';

import type {
  ScanPageColorKey,
  ScanPageLayout,
  ScanPageVariant,
  ScanSectionDefaults,
} from '#/api/core/brand-page-template';

import { computed, ref } from 'vue';

import { Checkbox, Form, FormItem, Input, Select } from 'ant-design-vue';

import { scanPageColorKeys } from '#/api/core/brand-page-template';
import { $t } from '#/locales';

import ScanDefaultFields from './scan-default-fields.vue';
import ContentAttachments from './content-attachments.vue';
import { contentAttachmentRole } from './content-attachment-role';
import {
  complianceKeys,
  complianceTitle,
  documentTitle,
  expandHidden,
  expandSections,
  groupedHidden,
  groupedSectionKeys,
} from './compliance-section';
import ScanEditorSwitch from './scan-editor-switch.vue';
import ScanLayoutItemList from './scan-layout-item-list.vue';
import ScanPageTitleFields from './scan-page-title-fields.vue';

const props = defineProps<{
  brandId?: string;
  disabled?: boolean;
  displayLocale?: string;
  hideTitles?: boolean;
  includeEmptySections?: boolean;
  sections?: ScanPageLayoutSection[];
  useBrandWebsite?: boolean;
}>();

const value = defineModel<ScanPageLayout>({ required: true });
function attachmentRole(key: string) {
  return props.brandId && props.useBrandWebsite ? contentAttachmentRole[key] : undefined;
}
function sampleAttachments(section: ScanPageLayoutSection) {
  if (!props.useBrandWebsite) return section.attachments;
  const defaults = new Set(value.value.default_attachments?.map((item) => item.slot_key));
  return section.attachments.filter((item) => !defaults.has(item.key));
}
const fieldSection = defineModel<string>('section');
const panel = ref<'content' | 'layout'>('content');
const summarySection = computed(() =>
  props.sections?.find(({ key }) => key === 'summary'),
);
const members = computed(() =>
  props.useBrandWebsite || props.includeEmptySections
    ? complianceKeys.filter((id) => props.sections?.some(({ key }) => key === id))
    : [],
);
const sections = computed(() => {
  const items = props.sections ?? [];
  if (!members.value.length) return items;
  const primary = members.value[0]!;
  const entry = items.find(({ key }) => key === primary)!;
  const title = props.displayLocale
    ? documentTitle(entry.label, props.displayLocale)
    : complianceTitle(
        props.useBrandWebsite ? value.value.content_defaults?.[primary]?.title : entry.label,
        $t('content-editor.compliance'),
      );
  return groupedSectionKeys(items.map(({ key }) => key)).map((key) =>
    key === primary
      ? { ...entry, label: title, originalLabel: title, number: '11' }
      : items.find((item) => item.key === key)!,
  );
});
const numberedSections = computed(() => sections.value.filter(({ key }) => key !== 'summary'));
const sectionOrder = computed(() => members.value.length === 2
  ? groupedSectionKeys(value.value.section_order ?? [])
  : value.value.section_order);
const hiddenSections = computed(() => groupedHidden(value.value.hidden_sections, members.value));
const colorPattern = /^#[0-9a-f]{6}$/i;
const variants = computed(() =>
  ['brand_default', 'single_column', 'wide'].map((variant) => ({
    label: $t(`scan-template.variants.${variant}`),
    value: variant,
  })),
);
const fieldSections = computed(() =>
  sections.value.filter(
    ({ fields, groups, attachments, images, number }) =>
      ((props.useBrandWebsite || props.includeEmptySections) && number) ||
      fields.length ||
      attachments.length ||
      images?.length ||
      groups.some(({ rows }) => rows.length),
  ),
);
const fieldSectionOptions = computed(() =>
  fieldSections.value.map(({ key, label, number, originalLabel }) => {
    const title = members.value.includes(key) ? label :
      value.value.content_defaults?.[key]?.title.trim() || originalLabel;
    return {
      label: props.useBrandWebsite && number ? `${number} · ${title}` : label,
      value: key,
    };
  }),
);
const selectedSection = computed(
  () =>
    fieldSections.value.find(
      ({ key }) =>
        key === (fieldSection.value ?? (props.useBrandWebsite ? 'basic' : undefined)),
    ) ??
    fieldSections.value[0],
);
const hasDefaults = computed(() =>
  Boolean(props.useBrandWebsite && selectedSection.value?.number),
);
const collapseOriginalFields = computed(
  () =>
    hasDefaults.value &&
    [
      'composition',
      'declaration',
      'extinguishing',
      'safety',
      'specifications',
      'substances',
      'waste',
    ].includes(selectedSection.value?.key ?? ''),
);
const selectedParts = computed(() => {
  const selected = selectedSection.value;
  if (!selected) return [];
  if (!members.value.includes(selected.key)) return [selected];
  return members.value.map((id) => props.sections!.find(({ key }) => key === id)!);
});
function originalFields(section: ScanPageLayoutSection) {
  const defaults = value.value.content_defaults?.[section.key];
  if (!hasDefaults.value || !defaults) return section.fields;
  const ids = new Set(defaults.items.map(({ id }) => id));
  return section.fields.filter(({ key }) => !ids.has(key));
}
const homeOptions = computed(() =>
  ['inherit', 'show', 'hide'].map((mode) => ({
    label: $t(`scan-template.home.${mode}`),
    value: mode,
  })),
);

function setVariant(variant: unknown) {
  if (!variants.value.some(({ value }) => value === variant)) return;
  value.value = { ...value.value, variant: variant as ScanPageVariant };
}

function setDefaults(key: string, section: ScanSectionDefaults) {
  const defaults = { ...value.value.content_defaults, [key]: section };
  if (key === 'declaration' && defaults.reports && section.title !== value.value.content_defaults?.declaration?.title)
    defaults.reports = { ...defaults.reports, title: section.title };
  value.value = {
    ...value.value,
    content_defaults: defaults,
  };
}

function setHomeUrl(text: string) {
  value.value = { ...value.value, home_url: text || undefined };
}

function setHome(mode: unknown) {
  value.value = {
    ...value.value,
    home_visible: mode === 'inherit' ? undefined : mode === 'show',
  };
}

function setColor(key: ScanPageColorKey, color: string) {
  const colors = { ...value.value.colors };
  if (color.trim()) colors[key] = color.trim();
  else delete colors[key];
  value.value = { ...value.value, colors };
}

function previewColor(key: ScanPageColorKey) {
  const color = value.value.colors?.[key] ?? '';
  return colorPattern.test(color) ? color : '#000000';
}

function colorStatus(key: ScanPageColorKey) {
  const color = value.value.colors?.[key];
  return color && !colorPattern.test(color) ? 'error' : undefined;
}

function setGroupedItems(
  property:
    | 'field_order'
    | 'hidden_fields'
    | 'hidden_rows'
    | 'required_fields'
    | 'row_order',
  scope: string,
  keys: string[],
) {
  value.value = {
    ...value.value,
    [property]: { ...value.value[property], [scope]: keys },
  };
}

function setSummaryVisible(visible: boolean) {
  const hidden = new Set(value.value.hidden_sections);
  if (visible) hidden.delete('summary');
  else hidden.add('summary');
  value.value = { ...value.value, hidden_sections: [...hidden] };
}
</script>

<template>
  <div v-if="useBrandWebsite" class="mb-4">
    <ScanEditorSwitch
      v-model="panel"
      :label="$t('scan-template.brandDefaultLayout')"
    />
  </div>
  <Form
    v-show="!useBrandWebsite || panel === 'layout'"
    layout="vertical"
    :disabled="disabled"
  >
    <FormItem :label="$t('scan-template.variant')">
      <Select
        :value="value.variant ?? 'brand_default'"
        :options="variants"
        @update:value="setVariant"
      />
    </FormItem>
    <ScanPageTitleFields
      v-if="!hideTitles"
      :model-value="value"
      :disabled="disabled"
      @update:model-value="value = { ...value, ...$event }"
    />
    <div class="grid gap-x-4 sm:grid-cols-2">
      <FormItem v-if="!useBrandWebsite" :label="$t('scan-template.homeUrl')">
        <Input
          :value="value.home_url ?? ''"
          :maxlength="2048"
          placeholder="https://"
          allow-clear
          @update:value="setHomeUrl"
        />
      </FormItem>
      <FormItem
        :class="{ 'sm:col-span-2': useBrandWebsite }"
        :label="$t('scan-template.homeVisibility')"
      >
        <Select
          :value="
            value.home_visible === undefined
              ? 'inherit'
              : value.home_visible
                ? 'show'
                : 'hide'
          "
          :options="homeOptions"
          @update:value="setHome"
        />
        <p
          v-if="useBrandWebsite"
          class="mb-0 mt-1 text-xs text-muted-foreground"
        >
          {{ $t('scan-template.homeUsesBrandWebsite') }}
        </p>
      </FormItem>
    </div>
    <div class="grid gap-x-4 sm:grid-cols-2">
      <FormItem
        v-for="key in scanPageColorKeys"
        :key="key"
        :label="$t(`scan-template.colors.${key}`)"
        :validate-status="colorStatus(key)"
      >
        <div class="flex items-center gap-2">
          <input
            type="color"
            class="h-8 w-9 shrink-0 cursor-pointer rounded border border-border bg-card p-0.5"
            :aria-label="$t(`scan-template.colors.${key}`)"
            :disabled="disabled"
            :value="previewColor(key)"
            @input="setColor(key, ($event.target as HTMLInputElement).value)"
          />
          <Input
            :value="value.colors?.[key] ?? ''"
            :aria-label="$t(`scan-template.colors.${key}`)"
            :maxlength="7"
            placeholder="#RRGGBB"
            allow-clear
            @update:value="(color) => setColor(key, color)"
          />
        </div>
      </FormItem>
    </div>
    <Checkbox
      v-if="summarySection"
      class="mb-3"
      :checked="!value.hidden_sections?.includes('summary')"
      :disabled="disabled"
      @update:checked="setSummaryVisible"
    >
      {{
        $t('content-editor.fieldVisibility', { field: summarySection.label })
      }}
    </Checkbox>
    <ScanLayoutItemList
      v-if="numberedSections.length"
      :label="$t('scan-template.sections')"
      :items="numberedSections"
      :order="sectionOrder"
      :hidden="hiddenSections"
      :disabled="disabled"
      @update:order="value = { ...value, section_order: expandSections($event, members) }"
      @update:hidden="value = { ...value, hidden_sections: expandHidden($event, value.hidden_sections, members) }"
    />
  </Form>
  <Form
    v-if="selectedSection && (!useBrandWebsite || panel === 'content')"
    layout="vertical"
    :disabled="disabled"
  >
    <FormItem
      :label="
        $t(
          useBrandWebsite
            ? 'scan-template.chooseSection'
            : 'scan-template.sectionContents',
        )
      "
    >
      <Select
        :value="selectedSection.key"
        :options="fieldSectionOptions"
        :disabled="false"
        :virtual="false"
        @update:value="fieldSection = String($event)"
      />
    </FormItem>
    <template v-for="(part, index) in selectedParts" :key="part.key">
    <ContentAttachments
      v-if="brandId && attachmentRole(part.key)"
      :brand-id="brandId"
      :disabled="!!disabled"
      :model-value="value.default_attachments ?? []"
      :role="attachmentRole(part.key)!"
      library-only
      class="mb-4"
      @update:model-value="value = { ...value, default_attachments: $event }"
    />
    <ScanDefaultFields
      v-if="hasDefaults && (!index || value.content_defaults?.[part.key]?.items.length)"
      :continuation="index > 0"
      :fields="originalFields(part)"
      :section="part.key"
      :model-value="value.content_defaults?.[part.key]"
      :original-title="selectedSection.originalLabel || selectedSection.label"
      :disabled="disabled"
      @update:model-value="setDefaults(part.key, $event)"
    />
    <component
      :is="collapseOriginalFields && !index ? 'details' : 'div'"
    >
      <summary
        v-if="collapseOriginalFields && !index"
        class="mb-2 cursor-pointer text-sm font-medium"
      >
        {{ $t('scan-template.moreFields') }}
      </summary>
      <ScanLayoutItemList
        :label="$t('scan-template.fields')"
        :items="originalFields(part)"
        :order="value.field_order?.[part.key]"
        :hidden="value.hidden_fields?.[part.key]"
        :required="value.required_fields?.[part.key] ?? []"
        :disabled="disabled"
        @update:order="
          setGroupedItems('field_order', part.key, $event)
        "
        @update:hidden="
          setGroupedItems('hidden_fields', part.key, $event)
        "
        @update:required="
          setGroupedItems('required_fields', part.key, $event)
        "
      />
      <ScanLayoutItemList
        v-if="selectedSection.summaryIdentity?.length"
        :label="$t('scan-template.summaryIdentity')"
        :items="selectedSection.summaryIdentity"
        :order="value.field_order?.summary"
        :hidden="value.hidden_fields?.summary"
        :required="value.required_fields?.summary ?? []"
        :disabled="disabled"
        @update:order="setGroupedItems('field_order', 'summary', $event)"
        @update:hidden="setGroupedItems('hidden_fields', 'summary', $event)"
        @update:required="setGroupedItems('required_fields', 'summary', $event)"
      />
      <ScanLayoutItemList
        v-if="selectedSection.summaryMetadata?.length"
        :label="$t('scan-template.summaryMetadata')"
        :items="selectedSection.summaryMetadata"
        :hidden="value.hidden_fields?.summary"
        :required="value.required_fields?.summary ?? []"
        :disabled="disabled"
        fixed-order
        @update:hidden="setGroupedItems('hidden_fields', 'summary', $event)"
        @update:required="setGroupedItems('required_fields', 'summary', $event)"
      />
      <ScanLayoutItemList
        v-for="group in part.groups"
        :key="group.key"
        :label="$t('scan-template.rowGroup', { group: group.label })"
        :items="group.rows"
        :order="value.row_order?.[group.key]"
        :hidden="value.hidden_rows?.[group.key]"
        :disabled="disabled"
        @update:order="setGroupedItems('row_order', group.key, $event)"
        @update:hidden="setGroupedItems('hidden_rows', group.key, $event)"
      />
      <ScanLayoutItemList
        :label="$t('content-editor.attachments')"
        :items="sampleAttachments(part)"
        :order="value.attachment_order"
        :hidden="value.hidden_attachments"
        :disabled="disabled"
        @update:order="value = { ...value, attachment_order: $event }"
        @update:hidden="value = { ...value, hidden_attachments: $event }"
      />
      <ScanLayoutItemList
        v-if="part.images?.length"
        :label="$t('scan-template.inlineImages')"
        :items="part.images"
        :hidden="value.hidden_attachments"
        :disabled="disabled"
        fixed-order
        @update:hidden="value = { ...value, hidden_attachments: $event }"
      />
    </component>
    </template>
  </Form>
</template>
