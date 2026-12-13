<script lang="ts" setup>
import type {
  ScanPageColorKey,
  ScanPageLayout,
  ScanPageVariant,
} from '#/api/core/brand-page-template';

import type { ScanPageLayoutSection } from './scan-page-layout-options';

import { computed, ref } from 'vue';

import { Checkbox, Form, FormItem, Input, Select } from 'ant-design-vue';

import { scanPageColorKeys } from '#/api/core/brand-page-template';
import { $t } from '#/locales';

import ScanLayoutItemList from './scan-layout-item-list.vue';
import ScanPageTitleFields from './scan-page-title-fields.vue';

const props = defineProps<{
  disabled?: boolean;
  hideTitles?: boolean;
  sections?: ScanPageLayoutSection[];
  useBrandWebsite?: boolean;
}>();

const value = defineModel<ScanPageLayout>({ required: true });
const fieldSection = ref<string>();
const summarySection = computed(() =>
  props.sections?.find(({ key }) => key === 'summary'),
);
const numberedSections = computed(
  () => props.sections?.filter(({ key }) => key !== 'summary') ?? [],
);
const colorPattern = /^#[0-9a-f]{6}$/i;
const variants = computed(() =>
  ['brand_default', 'single_column', 'wide'].map((variant) => ({
    label: $t(`scan-template.variants.${variant}`),
    value: variant,
  })),
);
const fieldSections = computed(() =>
  (props.sections ?? []).filter(
    ({ fields, groups, attachments, images }) =>
      fields.length ||
      attachments.length ||
      images?.length ||
      groups.some(({ rows }) => rows.length),
  ),
);
const fieldSectionOptions = computed(() =>
  fieldSections.value.map(({ key, label }) => ({ label, value: key })),
);
const selectedSection = computed(
  () =>
    fieldSections.value.find(({ key }) => key === fieldSection.value) ??
    fieldSections.value[0],
);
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
  <Form layout="vertical" :disabled="disabled">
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
      :order="value.section_order"
      :hidden="value.hidden_sections"
      :disabled="disabled"
      @update:order="value = { ...value, section_order: $event }"
      @update:hidden="value = { ...value, hidden_sections: $event }"
    />
    <div v-if="selectedSection">
      <FormItem :label="$t('scan-template.sectionContents')">
        <Select
          :value="selectedSection.key"
          :options="fieldSectionOptions"
          :disabled="false"
          @update:value="fieldSection = String($event)"
        />
      </FormItem>
      <p v-if="useBrandWebsite" class="mb-3 text-xs text-muted-foreground">
        {{ $t('scan-template.sampleItemsHint') }}
      </p>
      <p v-if="useBrandWebsite" class="mb-3 text-xs text-muted-foreground">
        {{ $t('scan-template.visibilityHint') }}
      </p>
      <ScanLayoutItemList
        :label="$t('scan-template.fields')"
        :items="selectedSection.fields"
        :order="value.field_order?.[selectedSection.key]"
        :hidden="value.hidden_fields?.[selectedSection.key]"
        :required="value.required_fields?.[selectedSection.key] ?? []"
        :disabled="disabled"
        @update:order="
          setGroupedItems('field_order', selectedSection.key, $event)
        "
        @update:hidden="
          setGroupedItems('hidden_fields', selectedSection.key, $event)
        "
        @update:required="
          setGroupedItems('required_fields', selectedSection.key, $event)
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
        v-for="group in selectedSection.groups"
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
        :items="selectedSection.attachments"
        :order="value.attachment_order"
        :hidden="value.hidden_attachments"
        :disabled="disabled"
        @update:order="value = { ...value, attachment_order: $event }"
        @update:hidden="value = { ...value, hidden_attachments: $event }"
      />
      <ScanLayoutItemList
        v-if="selectedSection.images?.length"
        :label="$t('scan-template.inlineImages')"
        :items="selectedSection.images"
        :hidden="value.hidden_attachments"
        :disabled="disabled"
        fixed-order
        @update:hidden="value = { ...value, hidden_attachments: $event }"
      />
    </div>
  </Form>
</template>
