<script lang="ts" setup>
import type { BatchBasicInfo } from '#/api/core/catalog';
import type {
  MeasuredField,
  MeasurementValue,
} from '#/api/core/product-content';

import { Button, FormItem, Input, Popconfirm } from 'ant-design-vue';

import { measuredFields } from '#/api/core/product-content';
import { $t } from '#/locales';

import { basicFields } from './catalog-state';
import ContentMeasurementInput from './content-measurement-input.vue';

const props = defineProps<{
  factoryLocationLabel?: string;
  idPrefix: string;
  units?: Record<string, string>;
  measurements?: Partial<Record<MeasuredField, MeasurementValue>>;
  placeholders?: BatchBasicInfo;
  values: BatchBasicInfo;
}>();
const emit = defineEmits<{
  change: [field: keyof BatchBasicInfo, value: string];
  measure: [field: MeasuredField, value: MeasurementValue];
}>();

function isMeasured(field: keyof BatchBasicInfo): field is MeasuredField {
  return measuredFields.some((key) => key === field);
}

const supportedUnits: Record<MeasuredField, string[]> = {
  approximate_weight: ['g', 'kg', 'mg'],
  nominal_energy: ['mWh', 'Wh', 'kWh'],
  rated_capacity: ['mAh', 'Ah'],
  rated_voltage: ['mV', 'V', 'kV'],
};

function measurement(field: MeasuredField): MeasurementValue | undefined {
  const saved = props.measurements?.[field];
  if (saved) return saved;
  const raw = props.values[field]?.trim();
  if (!raw) return { number: '', unit: '' };
  const match = /^([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s+([^\s]+)$/.exec(raw);
  const number = match?.[1];
  const unit = match?.[2];
  if (number && unit && supportedUnits[field].includes(unit))
    return { number, unit };
}
</script>

<template>
  <div class="dialog-form-fields sm:grid-cols-2">
    <FormItem
      v-for="field in basicFields"
      :key="field"
      :data-content-field="field"
      :html-for="`${idPrefix}-${field}`"
      :label="field === 'manufacture_location'
        ? factoryLocationLabel ?? $t('catalog.manufacture_location')
        : units?.[`sections.basic.fields.${field}.label`] ?? units?.[`ui.field_labels.${field}`] ?? $t(`catalog.${field}`)"
    >
      <ContentMeasurementInput
        v-if="isMeasured(field) && measurement(field)"
        :id="`${idPrefix}-${field}`"
        :value="measurement(field)"
        @change="emit('measure', field, $event)"
      />
      <template v-else>
        <Input
          :id="`${idPrefix}-${field}`"
          :maxlength="300"
          :placeholder="placeholders?.[field]"
          :value="values[field]"
          @update:value="emit('change', field, $event)"
        />
        <Popconfirm
          v-if="isMeasured(field)"
          :title="$t('content-editor.replaceMeasurementPrompt')"
          @confirm="emit('measure', field, { number: '', unit: '' })"
        >
          <Button size="small" type="link" class="!px-0">
            {{ $t('content-editor.useMeasurement') }}
          </Button>
        </Popconfirm>
      </template>
      <slot name="field-extra" :field="field" />
    </FormItem>
  </div>
</template>
