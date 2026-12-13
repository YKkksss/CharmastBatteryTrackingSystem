<script lang="ts" setup>
import type { BatchBasicInfo } from '#/api/core/catalog';
import type { BatchAttachment } from '#/api/core/files';
import type {
  ContentLayout,
  ContentRow,
  ContentSection,
  CustomFieldKind,
  CustomSection,
  CustomValue,
  Labelled,
  MeasuredField,
  MeasurementValue,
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
  Modal,
  Select,
  Space,
} from 'ant-design-vue';

import {
  contentImageSlots,
  hasCustomFieldValue,
  measuredFields,
} from '#/api/core/product-content';
import { $t } from '#/locales';

import ReadonlyValue from '#/components/readonly-value.vue';

import BasicInfoFields from './basic-info-fields.vue';
import { contentAttachmentRole } from './content-attachment-role';
import ContentAttachments from './content-attachments.vue';
import ContentImageField from './content-image-field.vue';
import CustomContentValue from './custom-content-value.vue';

const props = defineProps<{
  active: string;
  attachmentsDisabled: boolean;
  basic: BatchBasicInfo;
  brandId: string;
  contentOnly?: boolean;
  disabled: boolean;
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
const boundImages = computed(() => contentImageSlots(content.value));
const legacySymbolImages = computed(() =>
  attachments.value.filter(
    (item) =>
      item.role === 'symbol' &&
      item.media_type?.startsWith('image/') &&
      !boundImages.value.has(item.slot_key),
  ),
);
const allKinds: CustomFieldKind[] = [
  'text',
  'textarea',
  'https',
  'measurement',
  'date',
  'month',
  'image',
  'list',
  'table',
];
const fieldKinds = computed(() =>
  allKinds.map((value) => ({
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

function editMeasurement(key: MeasuredField, value: MeasurementValue) {
  content.value.basic_measurements ??= {};
  content.value.basic_measurements[key] = value;
  props.basic[key] =
    value.number.trim() && value.unit.trim()
      ? `${value.number.trim()} ${value.unit.trim()}`
      : '';
}

function removeImage(slot?: string) {
  if (slot)
    attachments.value = attachments.value.filter(
      (item) => item.slot_key !== slot,
    );
}

function removeRow(group: ContentRow[], index: number) {
  removeImage(group[index]?.image_slot_key);
  group.splice(index, 1);
}

function resetFieldValue(field: CustomValue) {
  if (typeof field.value !== 'string' && 'slot_key' in field.value) {
    removeImage(field.value.slot_key);
  }
  field.value = '';
}

function confirmFieldChange(prompt: string, action: () => void) {
  Modal.confirm({
    title: $t(`content-editor.${prompt}`),
    okText: $t('content-editor.confirmRemoveSection'),
    cancelText: $t('catalog.cancel'),
    zIndex: 1170,
    onOk: action,
  });
}

function changeKind(field: CustomValue, kind: CustomFieldKind) {
  if (field.kind === kind) return;
  const action = () => {
    resetFieldValue(field);
    field.kind = kind;
  };
  if (hasCustomFieldValue(field))
    confirmFieldChange('changeFieldTypePrompt', action);
  else action();
}

function removeField(field: CustomValue) {
  const fields = customFields.value;
  const action = () => {
    const index = fields.indexOf(field);
    if (index < 0) return;
    resetFieldValue(field);
    fields.splice(index, 1);
  };
  if (hasCustomFieldValue(field))
    confirmFieldChange('removeFieldPrompt', action);
  else action();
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
          <Checkbox
            v-if="!contentOnly"
            v-model:checked="selected.visible"
            class="mt-2"
          >
            {{ $t('content-editor.visible') }}
          </Checkbox>
        </FormItem>
        <template v-if="descriptor && section">
          <template v-if="active === 'basic'">
            <BasicInfoFields
              id-prefix="scan-content"
              :measurements="content.basic_measurements"
              :values="basic"
              @change="(key, value) => (basic[key] = value)"
              @measure="editMeasurement"
            >
              <template #field-extra="{ field }">
                <Checkbox
                  v-if="!contentOnly"
                  :checked="!content.basic_hidden.includes(field)"
                  class="mt-2"
                  @update:checked="hideBasic(field, !$event)"
                  >{{ $t('content-editor.visible') }}</Checkbox
                >
              </template>
            </BasicInfoFields>
            <fieldset v-if="identity" class="min-w-0 border-0 p-0">
              <legend class="mb-3 text-sm font-medium">
                {{ $t('catalog.batchIdentity') }}
              </legend>
              <div class="dialog-form-fields sm:grid-cols-2">
                <FormItem
                  v-for="item in layout.identity"
                  :key="item.key"
                  :data-content-field="item.key"
                  :label="label(item)"
                >
                  <ReadonlyValue
                    :label="label(item)"
                    :value="identity[item.key]"
                  />
                  <Checkbox
                    v-if="!contentOnly"
                    :checked="!content.basic_hidden.includes(item.key)"
                    class="mt-2"
                    @update:checked="hideBasic(item.key, !$event)"
                    >{{ $t('content-editor.visible') }}</Checkbox
                  >
                </FormItem>
              </div>
            </fieldset>
          </template>
          <template v-if="active === 'specifications'">
            <Alert
              show-icon
              type="info"
              :message="$t('content-editor.inheritedSpecifications')"
            />
            <div class="dialog-form-fields sm:grid-cols-2">
              <FormItem
                v-for="key in measuredFields"
                :key="key"
                :data-content-field="key"
                :label="$t(`catalog.${key}`)"
              >
                <ReadonlyValue
                  :label="$t(`catalog.${key}`)"
                  :value="basic[key]"
                />
              </FormItem>
            </div>
          </template>
          <div
            v-if="descriptor.fields.length"
            class="dialog-form-fields sm:grid-cols-2"
          >
            <template v-for="entry in descriptor.fields" :key="entry.key">
              <FormItem
                :label="label(entry)"
                :data-content-field="entry.key"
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
                  :type="
                    entry.kind === 'date' || entry.kind === 'month'
                      ? entry.kind
                      : 'text'
                  "
                  :placeholder="
                    entry.kind === 'https' ? httpsPlaceholder : undefined
                  "
                  :maxlength="6000"
                />
                <Checkbox
                  v-if="!contentOnly && section.fields[entry.key]"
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
              <FormItem
                v-if="active === 'waste' && group.key === 'symbols'"
                class="content-field-wide"
                :label="$t('content-editor.symbol')"
              >
                <ContentImageField
                  v-model="row.image_slot_key"
                  v-model:attachments="attachments"
                  :brand-id="brandId"
                  :disabled="attachmentsDisabled || disabled"
                  :legacy-images="legacySymbolImages"
                />
              </FormItem>
              <div
                class="content-field-wide flex flex-wrap items-center gap-2"
                :class="contentOnly ? 'justify-end' : 'justify-between'"
              >
                <Checkbox v-if="!contentOnly" v-model:checked="row.visible">
                  {{ $t('content-editor.visible') }}
                </Checkbox>
                <Space wrap>
                  <Button
                    v-if="!contentOnly"
                    size="small"
                    :aria-label="$t('content-editor.moveUp')"
                    :title="$t('content-editor.moveUp')"
                    :disabled="index === 0"
                    @click="orderedMove(section.groups[group.key]!, index, -1)"
                    ><template #icon
                      ><ArrowUp aria-hidden="true" class="size-4" /></template
                  ></Button>
                  <Button
                    v-if="!contentOnly"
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
                    @click="removeRow(section.groups[group.key]!, index)"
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
      :content-only="contentOnly"
      :excluded-slots="boundImages"
      :role="role"
      :disabled="attachmentsDisabled"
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
          :data-content-field="field.id"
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
                :value="field.kind"
                :options="fieldKinds"
                class="w-full"
                @update:value="changeKind(field, $event as CustomFieldKind)"
            /></FormItem>
            <FormItem
              :label="$t('content-editor.fieldValue')"
              :html-for="
                ['image', 'list', 'table'].includes(field.kind)
                  ? undefined
                  : `custom-${field.id}-value`
              "
              class="content-field-wide"
            >
              <CustomContentValue
                v-model="field.value"
                v-model:attachments="attachments"
                :id="`custom-${field.id}-value`"
                :kind="field.kind"
                :brand-id="brandId"
                :disabled="disabled"
                :attachments-disabled="attachmentsDisabled"
                :content-only="contentOnly"
              />
            </FormItem>
            <div
              class="content-field-wide flex flex-wrap items-center gap-2"
              :class="contentOnly ? 'justify-end' : 'justify-between'"
            >
              <Checkbox v-if="!contentOnly" v-model:checked="field.visible">
                {{ $t('content-editor.visible') }}
              </Checkbox>
              <Space wrap>
                <Button
                  v-if="!contentOnly"
                  size="small"
                  :aria-label="$t('content-editor.moveUp')"
                  :title="$t('content-editor.moveUp')"
                  :disabled="index === 0"
                  @click="orderedMove(customFields, index, -1)"
                  ><template #icon
                    ><ArrowUp aria-hidden="true" class="size-4" /></template
                ></Button>
                <Button
                  v-if="!contentOnly"
                  size="small"
                  :aria-label="$t('content-editor.moveDown')"
                  :title="$t('content-editor.moveDown')"
                  :disabled="index === customFields.length - 1"
                  @click="orderedMove(customFields, index, 1)"
                  ><template #icon
                    ><ArrowDown aria-hidden="true" class="size-4" /></template
                ></Button>
                <Button size="small" danger @click="removeField(field)"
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
