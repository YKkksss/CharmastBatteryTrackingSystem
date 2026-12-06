<script lang="ts" setup>
import type { BatchBasicInfo } from '#/api/core/catalog';
import type { BatchAttachment } from '#/api/core/files';
import type {
  ContentLayout,
  ContentRow,
  ContentSection,
  CustomSection,
  CustomValue,
  Labelled,
  ProductContent,
} from '#/api/core/product-content';

import { computed, ref, watch } from 'vue';
import { useI18n } from '@vben/locales';

import { ArrowDown, ArrowUp, Plus, Trash2 } from '@vben/icons';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Form,
  FormItem,
  Input,
  Select,
  Space,
} from 'ant-design-vue';

import { $t } from '#/locales';

import ReadonlyValue from '#/components/readonly-value.vue';

import BasicInfoFields from './basic-info-fields.vue';
import { basicFields } from './catalog-state';
import { contentAttachmentRole } from './content-attachment-role';
import ContentAttachments from './content-attachments.vue';

const props = defineProps<{
  active: string;
  basic: BatchBasicInfo;
  brandId: string;
  brandName: string;
  disabled: boolean;
  grouped?: boolean;
  identity?: Record<string, string>;
  layout: ContentLayout;
}>();
const content = defineModel<ProductContent>({ required: true });
const attachments = defineModel<BatchAttachment[]>('attachments', {
  required: true,
});
const { locale } = useI18n();
const httpsPlaceholder = 'https://';
const descriptor = computed(() =>
  props.layout.sections.find((item) => item.key === props.active),
);
const section = computed(() =>
  descriptor.value ? content.value.sections[props.active] : undefined,
);
const customSection = computed(() =>
  content.value.custom_sections.find((item) => item.id === props.active),
);
const selected = computed(() => section.value ?? customSection.value);
const titleInput = ref<string>();
const titleValue = computed(() => {
  return (
    titleInput.value ??
    (selected.value?.title.trim() ||
      (descriptor.value ? label(descriptor.value) : ''))
  );
});
watch(selected, () => {
  titleInput.value = undefined;
});
const customFields = computed(
  () => section.value?.custom ?? customSection.value?.fields ?? [],
);
const role = computed(() => contentAttachmentRole[props.active]);
const specificationFields: readonly (keyof BatchBasicInfo)[] = [
  'rated_voltage',
  'rated_capacity',
  'nominal_energy',
  'approximate_weight',
];
const moveSpecifications = computed(
  () => props.grouped && Boolean(content.value.sections.specifications),
);
const fieldsForSection = computed(() =>
  props.active === 'specifications'
    ? specificationFields
    : moveSpecifications.value
      ? basicFields.filter((field) => !specificationFields.includes(field))
      : basicFields,
);
const fieldKinds = computed(() =>
  ['text', 'textarea', 'https', 'date'].map((value) => ({
    label: $t(`content-editor.${value}`),
    value,
  })),
);

function label(item: Labelled) {
  return locale.value === 'zh-CN' ? item.zh : item.en;
}

function editTitle(value: string) {
  if (!selected.value) return;
  titleInput.value = value;
  selected.value.title = value;
}

function orderedMove<T>(items: T[], index: number, offset: number) {
  const destination = index + offset;
  if (destination < 0 || destination >= items.length) return;
  const [item] = items.splice(index, 1);
  if (item !== undefined) items.splice(destination, 0, item);
}

function hideBasic(key: string, hidden: boolean) {
  const keys = content.value.basic_hidden.filter((item) => item !== key);
  content.value.basic_hidden = hidden ? [...keys, key] : keys;
}

function addRow(group: ContentRow[]) {
  if (group.length >= 100) return;
  group.push({ id: crypto.randomUUID(), values: {}, visible: true });
}

function addField(block: ContentSection | CustomSection) {
  const fields = 'custom' in block ? block.custom : block.fields;
  if (fields.length < 40)
    fields.push({
      id: crypto.randomUUID(),
      kind: 'text',
      label: '',
      value: '',
      visible: true,
    } satisfies CustomValue);
}
</script>

<template>
  <div v-if="selected" class="grid gap-4">
    <Card size="small" class="dialog-form-section">
      <Form layout="vertical" :disabled="disabled" class="dialog-form-fields">
        <FormItem :label="$t('content-editor.sectionTitle')">
          <Input
            :aria-label="$t('content-editor.sectionTitle')"
            :value="titleValue"
            :maxlength="120"
            @blur="titleInput = undefined"
            @update:value="editTitle"
          />
          <Checkbox v-model:checked="selected.visible" class="mt-2">{{
            $t('content-editor.visible')
          }}</Checkbox>
        </FormItem>
        <template v-if="descriptor && section">
          <BasicInfoFields
            v-if="
              active === 'basic' ||
              (active === 'specifications' && moveSpecifications)
            "
            id-prefix="scan-content"
            :fields="fieldsForSection"
            :values="basic"
            @change="(key, value) => (basic[key] = value)"
          >
            <template #field-extra="{ field }">
              <Checkbox
                :checked="!content.basic_hidden.includes(field)"
                class="mt-2"
                @update:checked="hideBasic(field, !$event)"
                >{{ $t('content-editor.visible') }}</Checkbox
              >
            </template>
          </BasicInfoFields>
          <fieldset
            v-if="active === 'basic' && identity"
            class="min-w-0 border-0 p-0"
          >
            <legend class="mb-3 text-sm font-medium">
              {{ $t('catalog.batchIdentity') }}
            </legend>
            <div class="dialog-form-fields sm:grid-cols-2">
              <FormItem
                v-for="item in layout.identity"
                :key="item.key"
                :label="label(item)"
              >
                <ReadonlyValue
                  :label="label(item)"
                  :value="identity[item.key]"
                />
                <Checkbox
                  :checked="!content.basic_hidden.includes(item.key)"
                  class="mt-2"
                  @update:checked="hideBasic(item.key, !$event)"
                  >{{ $t('content-editor.visible') }}</Checkbox
                >
              </FormItem>
            </div>
          </fieldset>
          <Alert
            v-if="active === 'specifications' && !moveSpecifications"
            show-icon
            type="info"
            :message="$t('content-editor.inheritedSpecifications')"
          />
          <div
            v-if="descriptor.fields.length"
            class="dialog-form-fields sm:grid-cols-2"
          >
            <template v-for="entry in descriptor.fields" :key="entry.key">
              <FormItem
                :label="label(entry)"
                :class="{ 'sm:col-span-2': entry.kind === 'textarea' }"
              >
                <Input.TextArea
                  v-if="entry.kind === 'textarea' && section.fields[entry.key]"
                  v-model:value="section.fields[entry.key]!.value"
                  :rows="3"
                  :maxlength="6000"
                />
                <Input
                  v-else-if="section.fields[entry.key]"
                  v-model:value="section.fields[entry.key]!.value"
                  :type="entry.kind === 'date' ? 'date' : 'text'"
                  :placeholder="
                    entry.kind === 'https' ? httpsPlaceholder : undefined
                  "
                  :maxlength="6000"
                />
                <Checkbox
                  v-if="section.fields[entry.key]"
                  v-model:checked="section.fields[entry.key]!.visible"
                  class="mt-2"
                  >{{ $t('content-editor.visible') }}</Checkbox
                >
              </FormItem>
            </template>
          </div>
        </template>
      </Form>
    </Card>
    <template v-if="descriptor && section">
      <Card
        v-for="group in descriptor.groups"
        :key="group.key"
        size="small"
        :title="label(group)"
        class="dialog-form-section"
      >
        <template #extra>
          <Button
            size="small"
            :disabled="
              disabled || (section.groups[group.key]?.length ?? 0) >= 100
            "
            @click="addRow(section.groups[group.key]!)"
            ><template #icon
              ><Plus aria-hidden="true" class="size-4"
            /></template>
            {{ $t('content-editor.addRow') }}
          </Button>
        </template>
        <div class="grid gap-3">
          <div
            v-for="(row, index) in section.groups[group.key]"
            :key="row.id"
            class="content-field-card"
          >
            <Form
              layout="vertical"
              :disabled="disabled"
              class="dialog-form-fields content-field-controls"
            >
              <FormItem
                v-for="entry in group.fields"
                :key="entry.key"
                :label="label(entry)"
                :class="{ 'content-field-wide': entry.kind === 'textarea' }"
              >
                <Input.TextArea
                  v-if="entry.kind === 'textarea'"
                  v-model:value="row.values[entry.key]"
                  :rows="3"
                  :maxlength="6000"
                />
                <Input
                  v-else
                  v-model:value="row.values[entry.key]"
                  :placeholder="
                    entry.kind === 'https' ? httpsPlaceholder : undefined
                  "
                  :maxlength="6000"
                />
              </FormItem>
              <div
                class="content-field-wide flex flex-wrap items-center justify-between gap-2"
              >
                <Checkbox v-model:checked="row.visible">{{
                  $t('content-editor.visible')
                }}</Checkbox>
                <Space wrap>
                  <Button
                    size="small"
                    :aria-label="$t('content-editor.moveUp')"
                    :title="$t('content-editor.moveUp')"
                    :disabled="index === 0"
                    @click="orderedMove(section.groups[group.key]!, index, -1)"
                    ><template #icon
                      ><ArrowUp aria-hidden="true" class="size-4" /></template
                  ></Button>
                  <Button
                    size="small"
                    :aria-label="$t('content-editor.moveDown')"
                    :title="$t('content-editor.moveDown')"
                    :disabled="index === section.groups[group.key]!.length - 1"
                    @click="orderedMove(section.groups[group.key]!, index, 1)"
                    ><template #icon
                      ><ArrowDown aria-hidden="true" class="size-4" /></template
                  ></Button>
                  <Button
                    size="small"
                    danger
                    @click="section.groups[group.key]!.splice(index, 1)"
                    ><template #icon
                      ><Trash2 aria-hidden="true" class="size-4" /></template
                    >{{ $t('content-editor.remove') }}</Button
                  >
                </Space>
              </div>
            </Form>
          </div>
        </div>
      </Card>
    </template>
    <ContentAttachments
      v-if="role"
      :key="role"
      v-model="attachments"
      :brand-id="brandId"
      :brand-name="brandName"
      :role="role"
      :disabled="disabled"
    />
    <Card
      v-if="active !== 'summary' && (customFields.length || !disabled)"
      size="small"
      class="dialog-form-section"
    >
      <template #title>{{ $t('content-editor.customFields') }}</template>
      <template #extra
        ><Button
          size="small"
          :disabled="disabled || customFields.length >= 40"
          @click="addField(selected)"
          ><template #icon><Plus aria-hidden="true" class="size-4" /></template
          >{{ $t('content-editor.addField') }}</Button
        ></template
      >
      <div class="grid gap-3">
        <div
          v-for="(field, index) in customFields"
          :key="field.id"
          class="content-field-card"
        >
          <Form
            layout="vertical"
            :disabled="disabled"
            class="dialog-form-fields content-field-controls"
          >
            <FormItem
              :label="$t('content-editor.fieldName')"
              :html-for="`custom-${field.id}-label`"
              required
              ><Input
                :id="`custom-${field.id}-label`"
                v-model:value="field.label"
                :maxlength="120"
            /></FormItem>
            <FormItem
              :label="$t('content-editor.fieldType')"
              :html-for="`custom-${field.id}-kind`"
              ><Select
                :id="`custom-${field.id}-kind`"
                v-model:value="field.kind"
                :options="fieldKinds"
                class="w-full"
            /></FormItem>
            <FormItem
              :label="$t('content-editor.fieldValue')"
              :html-for="`custom-${field.id}-value`"
              class="content-field-wide"
            >
              <Input.TextArea
                v-if="field.kind === 'textarea'"
                :id="`custom-${field.id}-value`"
                v-model:value="field.value"
                :rows="3"
                :maxlength="6000"
              />
              <Input
                v-else
                :id="`custom-${field.id}-value`"
                v-model:value="field.value"
                :type="field.kind === 'date' ? 'date' : 'text'"
                :placeholder="
                  field.kind === 'https' ? httpsPlaceholder : undefined
                "
                :maxlength="6000"
              />
            </FormItem>
            <div
              class="content-field-wide flex flex-wrap items-center justify-between gap-2"
            >
              <Checkbox v-model:checked="field.visible">{{
                $t('content-editor.visible')
              }}</Checkbox>
              <Space wrap>
                <Button
                  size="small"
                  :aria-label="$t('content-editor.moveUp')"
                  :title="$t('content-editor.moveUp')"
                  :disabled="index === 0"
                  @click="orderedMove(customFields, index, -1)"
                  ><template #icon
                    ><ArrowUp aria-hidden="true" class="size-4" /></template
                ></Button>
                <Button
                  size="small"
                  :aria-label="$t('content-editor.moveDown')"
                  :title="$t('content-editor.moveDown')"
                  :disabled="index === customFields.length - 1"
                  @click="orderedMove(customFields, index, 1)"
                  ><template #icon
                    ><ArrowDown aria-hidden="true" class="size-4" /></template
                ></Button>
                <Button
                  size="small"
                  danger
                  @click="customFields.splice(index, 1)"
                  ><template #icon
                    ><Trash2 aria-hidden="true" class="size-4" /></template
                  >{{ $t('content-editor.remove') }}</Button
                >
              </Space>
            </div>
          </Form>
        </div>
      </div>
    </Card>
  </div>
</template>

<style scoped>
.content-field-card {
  container-type: inline-size;
  min-inline-size: 0;
  padding: 1rem;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius);
  background: hsl(var(--muted) / 25%);
}

.content-field-controls {
  grid-template-columns: minmax(0, 1fr);
  row-gap: 1rem;
}

.content-field-wide {
  grid-column: 1 / -1;
}

@container (min-width: 28rem) {
  .content-field-controls {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
