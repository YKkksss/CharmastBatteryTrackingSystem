<script lang="ts" setup>
import type { CatalogModel } from '#/api/core/catalog';
import type { ModelNames } from '#/api/core/product-content';

import { useId } from 'vue';

import { Card, Checkbox, Form, FormItem, Input } from 'ant-design-vue';

import ReadonlyValue from '#/components/readonly-value.vue';
import { $t } from '#/locales';

import { displayTime } from './catalog-state';

defineProps<{
  brandName: string;
  contentOnly?: boolean;
  identityDisabled: boolean;
  visibilityDisabled: boolean;
  model: CatalogModel;
}>();
const names = defineModel<ModelNames>('names', { required: true });
const hidden = defineModel<string[]>('hidden', { required: true });
const inputId = useId();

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
    <Form class="dialog-form-fields sm:grid-cols-2" layout="vertical">
      <FormItem
        :html-for="`${inputId}-brand_model`"
        :label="$t('catalog.brandModel')"
        required
      >
        <Input
          :id="`${inputId}-brand_model`"
          :disabled="identityDisabled"
          aria-required="true"
          :maxlength="120"
          :value="names.brand_model"
          @update:value="names = { ...names, brand_model: $event }"
        />
        <Checkbox
          v-if="!contentOnly"
          :disabled="visibilityDisabled"
          :aria-label="
            $t('content-editor.fieldVisibility', { field: $t('catalog.brandModel') })
          "
          :checked="!hidden.includes('model')"
          class="mt-2"
          @update:checked="changeVisibility('model', $event)"
        >
          {{ $t('content-editor.visible') }}
        </Checkbox>
      </FormItem>
      <FormItem :label="$t('catalog.brand')">
        <ReadonlyValue :label="$t('catalog.brand')" :value="brandName" />
        <Checkbox
          v-if="!contentOnly"
          :disabled="visibilityDisabled"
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
