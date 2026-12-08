<script lang="ts" setup>
import type { CatalogModel } from '#/api/core/catalog';
import type { ModelNames } from '#/api/core/product-content';

import { useId } from 'vue';

import { Card, Checkbox, Form, FormItem, Input } from 'ant-design-vue';

import ReadonlyValue from '#/components/readonly-value.vue';
import { $t } from '#/locales';

import { displayTime } from './catalog-state';

defineProps<{ brandName: string; disabled: boolean; model: CatalogModel }>();
const names = defineModel<ModelNames>('names', { required: true });
const hidden = defineModel<string[]>('hidden', { required: true });
const inputId = useId();
const fields = [
  { key: 'brand_model', label: 'catalog.brandModel', publicKey: 'model' },
  {
    key: 'factory_model',
    label: 'catalog.factoryModel',
    publicKey: 'factory_model',
  },
] as const;

function changeVisibility(key: string, visible: boolean) {
  const otherFields = hidden.value.filter((field) => field !== key);
  hidden.value = visible ? otherFields : [...otherFields, key];
}
</script>

<template>
  <Card
    size="small"
    :title="$t('content-editor.identificationManufacturing')"
    class="dialog-form-section"
  >
    <Form
      :disabled="disabled"
      class="dialog-form-fields sm:grid-cols-2"
      layout="vertical"
    >
      <FormItem
        v-for="field in fields"
        :key="field.key"
        :extra="
          field.key === 'brand_model' && model.qr_identity_locked
            ? $t('catalog.brandModelLocked')
            : undefined
        "
        :html-for="`${inputId}-${field.key}`"
        :label="$t(field.label)"
        :required="field.key === 'brand_model'"
      >
        <Input
          :id="`${inputId}-${field.key}`"
          :aria-required="field.key === 'brand_model'"
          :maxlength="120"
          :placeholder="
            field.key === 'factory_model'
              ? $t('catalog.optionalInput')
              : undefined
          "
          :readonly="field.key === 'brand_model' && model.qr_identity_locked"
          :value="
            field.key === 'brand_model' && model.qr_identity_locked
              ? model.brand_model
              : names[field.key]
          "
          @update:value="names = { ...names, [field.key]: $event }"
        />
        <Checkbox
          :aria-label="
            $t('content-editor.fieldVisibility', { field: $t(field.label) })
          "
          :checked="!hidden.includes(field.publicKey)"
          class="mt-2"
          @update:checked="changeVisibility(field.publicKey, $event)"
        >
          {{ $t('content-editor.visible') }}
        </Checkbox>
      </FormItem>
      <FormItem :label="$t('catalog.brand')">
        <ReadonlyValue :label="$t('catalog.brand')" :value="brandName" />
        <Checkbox
          :aria-label="
            $t('content-editor.fieldVisibility', { field: $t('catalog.brand') })
          "
          :checked="!hidden.includes('brand_name')"
          class="mt-2"
          @update:checked="changeVisibility('brand_name', $event)"
        >
          {{ $t('content-editor.visible') }}
        </Checkbox>
      </FormItem>
    </Form>
    <section class="border-t border-border pt-3">
      <h3 class="mb-2 text-sm font-medium">
        {{ $t('content-editor.internalModelInfo') }}
      </h3>
      <dl class="grid gap-3 text-sm sm:grid-cols-[2fr_1fr_1fr]">
        <div class="min-w-0">
          <dt class="text-muted-foreground">{{ $t('catalog.modelKey') }}</dt>
          <dd class="m-0 wrap-anywhere">{{ model.model_key }}</dd>
        </div>
        <div class="min-w-0">
          <dt class="text-muted-foreground">
            {{ $t('catalog.lastModifiedBy') }}
          </dt>
          <dd class="m-0 wrap-anywhere">{{ model.updated_by_name ?? '—' }}</dd>
        </div>
        <div class="min-w-0">
          <dt class="text-muted-foreground">
            {{ $t('catalog.lastModifiedAt') }}
          </dt>
          <dd class="m-0">{{ displayTime(model.updated_at) }}</dd>
        </div>
      </dl>
    </section>
  </Card>
</template>
