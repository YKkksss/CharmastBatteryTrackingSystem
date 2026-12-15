<script lang="ts" setup>
import type { BatchAttachment } from '#/api/core/files';
import type { CustomValue } from '#/api/core/product-content';

import { computed } from 'vue';

import { ArrowDown, ArrowUp, Plus, Trash2 } from '@vben/icons';
import {
  Button,
  FormItem,
  Input,
  Popconfirm,
  Space,
} from 'ant-design-vue';

import { $t } from '#/locales';

import ContentImageField from './content-image-field.vue';
import ContentMeasurementInput from './content-measurement-input.vue';
import ContentVisibility from './content-visibility.vue';

const props = defineProps<{
  attachmentsDisabled: boolean;
  brandId: string;
  contentOnly?: boolean;
  disabled: boolean;
  id: string;
  kind: CustomValue['kind'];
}>();
const value = defineModel<CustomValue['value']>({ required: true });
const hiddenRows = defineModel<string[]>('hiddenRows');
const attachments = defineModel<BatchAttachment[]>('attachments', {
  required: true,
});
const scalar = computed(() =>
  typeof value.value === 'string' ? value.value : '',
);
const measurement = computed(() =>
  typeof value.value !== 'string' && 'number' in value.value
    ? value.value
    : undefined,
);
const imageSlot = computed(() =>
  typeof value.value !== 'string' && 'slot_key' in value.value
    ? value.value.slot_key
    : undefined,
);
const list = computed(() =>
  typeof value.value !== 'string' && 'items' in value.value
    ? value.value
    : undefined,
);
const table = computed(() =>
  typeof value.value !== 'string' && 'rows' in value.value
    ? value.value
    : undefined,
);
const rows = computed(() =>
  props.kind === 'list' ? (list.value?.items ?? []) : (table.value?.rows ?? []),
);
const inputType = computed(() =>
  props.kind === 'date' || props.kind === 'month' ? props.kind : 'text',
);

function moveRow<T>(items: T[], index: number, offset: number) {
  const destination = index + offset;
  if (destination < 0 || destination >= items.length) return;
  const [item] = items.splice(index, 1);
  if (item !== undefined) items.splice(destination, 0, item);
}

function reorder(index: number, offset: number) {
  if (list.value) moveRow(list.value.items, index, offset);
  if (table.value) moveRow(table.value.rows, index, offset);
}

function remove(index: number) {
  if (list.value) list.value.items.splice(index, 1);
  if (table.value) table.value.rows.splice(index, 1);
}

function addRow() {
  if (rows.value.length >= 100) return;
  const row = { id: crypto.randomUUID(), visible: true };
  if (props.kind === 'list') {
    const item = { ...row, value: '' };
    if (list.value) list.value.items.push(item);
    else value.value = { items: [item] };
  } else if (table.value?.columns.length) {
    table.value.rows.push({ ...row, values: {} });
  }
}

function addColumn() {
  if ((table.value?.columns.length ?? 0) >= 12) return;
  const column = { id: crypto.randomUUID(), label: '' };
  if (table.value) table.value.columns.push(column);
  else value.value = { columns: [column], rows: [] };
}

function removeColumn(index: number, id: string) {
  if (!table.value) return;
  table.value.columns.splice(index, 1);
  for (const row of table.value.rows) delete row.values[id];
  if (!table.value.columns.length) table.value.rows = [];
}
</script>

<template>
  <ContentMeasurementInput
    v-if="kind === 'measurement'"
    :id="id"
    :value="measurement"
    @change="value = $event"
  />
  <ContentImageField
    v-else-if="kind === 'image'"
    v-model:attachments="attachments"
    :brand-id="brandId"
    :disabled="disabled || attachmentsDisabled"
    :model-value="imageSlot"
    @update:model-value="value = $event ? { slot_key: $event } : ''"
  />
  <div
    v-else-if="kind === 'list' || kind === 'table'"
    role="group"
    :aria-label="$t('content-editor.fieldValue')"
    class="grid gap-3"
  >
    <template v-if="kind === 'table'">
      <div
        v-for="(column, index) in table?.columns"
        :key="column.id"
        class="flex items-center gap-2"
      >
        <Input
          :id="index === 0 ? id : undefined"
          v-model:value="column.label"
          :aria-label="$t('content-editor.columnName')"
          :placeholder="$t('content-editor.columnName')"
          :maxlength="120"
        />
        <Popconfirm
          :title="$t('content-editor.removeColumnPrompt')"
          @confirm="removeColumn(index, column.id)"
        >
          <Button size="small" danger :aria-label="$t('content-editor.remove')">
            <template #icon
              ><Trash2 aria-hidden="true" class="size-4"
            /></template>
          </Button>
        </Popconfirm>
      </div>
      <div>
        <Button
          size="small"
          :disabled="(table?.columns.length ?? 0) >= 12"
          @click="addColumn"
        >
          <template #icon><Plus aria-hidden="true" class="size-4" /></template>
          {{ $t('content-editor.addColumn') }}
        </Button>
      </div>
    </template>
    <div
      v-for="(row, index) in rows"
      :key="row.id"
      class="grid min-w-0 gap-2 rounded border border-border p-3"
    >
      <Input.TextArea
        v-if="'value' in row"
        v-model:value="row.value"
        :id="index === 0 ? id : undefined"
        :aria-label="$t('content-editor.listItem')"
        :maxlength="6000"
        :rows="2"
      />
      <template v-else>
        <FormItem
          v-for="column in table?.columns"
          :key="column.id"
          :html-for="`${id}-${row.id}-${column.id}`"
          :label="column.label || $t('content-editor.columnName')"
        >
          <Input.TextArea
            :id="`${id}-${row.id}-${column.id}`"
            v-model:value="row.values[column.id]"
            :maxlength="6000"
            :rows="2"
          />
        </FormItem>
      </template>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <ContentVisibility
          v-model:checked="row.visible"
          v-model:hidden="hiddenRows"
          :item-key="row.id"
          :label="$t('scan-template.unnamedRow', { index: index + 1 })"
        />
        <Space v-if="!disabled" class="ml-auto" wrap>
          <Button
            v-if="!contentOnly"
            size="small"
            :aria-label="$t('content-editor.moveUp')"
            :disabled="index === 0"
            @click="reorder(index, -1)"
            ><template #icon
              ><ArrowUp aria-hidden="true" class="size-4" /></template
          ></Button>
          <Button
            v-if="!contentOnly"
            size="small"
            :aria-label="$t('content-editor.moveDown')"
            :disabled="index === rows.length - 1"
            @click="reorder(index, 1)"
            ><template #icon
              ><ArrowDown aria-hidden="true" class="size-4" /></template
          ></Button>
          <Button size="small" danger @click="remove(index)">
            <template #icon
              ><Trash2 aria-hidden="true" class="size-4"
            /></template>
            {{ $t('content-editor.remove') }}
          </Button>
        </Space>
      </div>
    </div>
    <div v-if="kind === 'list' || table?.columns.length">
      <Button size="small" :disabled="rows.length >= 100" @click="addRow">
        <template #icon><Plus aria-hidden="true" class="size-4" /></template>
        {{ $t('content-editor.addRow') }}
      </Button>
    </div>
  </div>
  <Input.TextArea
    v-else-if="kind === 'textarea'"
    :id="id"
    :value="scalar"
    :rows="3"
    :maxlength="6000"
    @update:value="value = $event"
  />
  <Input
    v-else
    :id="id"
    :value="scalar"
    :type="inputType"
    :placeholder="kind === 'https' ? 'https://' : undefined"
    :maxlength="6000"
    @update:value="value = $event"
  />
</template>
