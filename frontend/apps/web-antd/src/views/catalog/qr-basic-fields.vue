<script setup lang="ts">
import type { CopyOption, QrBasicInfo } from '#/api/core/model-qr';

import { computed, ref } from 'vue';

import { FormItem, Input } from 'ant-design-vue';

import { $t } from '#/locales';

const props = defineProps<{
  disabled: boolean;
  initial?: QrBasicInfo;
  options?: CopyOption[];
}>();

const name = ref(props.initial?.qr_name ?? '');
const quantity = ref(String(props.initial?.requested_quantity ?? ''));
const po = ref(props.initial?.po_number ?? '');
const sn = ref(props.initial?.sn_code ?? '');
const duplicate = computed(() => props.options?.some(
  (x) => x.qr_name.toLowerCase() === name.value.trim().toLowerCase(),
));
const invalidQuantity = computed(() => {
  const value = quantity.value.trim();
  return !!value && (!/^\d+$/.test(value) || Number(value) < 1 || Number(value) > 2_147_483_647);
});
const input = computed<QrBasicInfo | undefined>(() => {
  const qr_name = name.value.trim();
  if (!qr_name || duplicate.value || invalidQuantity.value) return;
  return {
    po_number: po.value.trim() || null,
    qr_name,
    requested_quantity: quantity.value.trim() ? Number(quantity.value) : null,
    sn_code: sn.value.trim() || null,
  };
});
defineExpose({ input });
</script>

<template>
  <FormItem required :label="$t('model-qr.name')" :validate-status="duplicate ? 'error' : undefined"
    :help="duplicate ? $t('model-qr.duplicate') : undefined">
    <Input v-model:value="name" :disabled="disabled" :maxlength="50" show-count
      :aria-label="$t('model-qr.name')" :placeholder="$t('model-qr.nameHint')" />
  </FormItem>
  <FormItem :label="$t('model-qr.requestedQuantity')" :validate-status="invalidQuantity ? 'error' : undefined"
    :help="invalidQuantity ? $t('model-qr.invalidQuantity') : undefined">
    <Input v-model:value="quantity" inputmode="numeric" :disabled="disabled" allow-clear
      :aria-label="$t('model-qr.requestedQuantity')" :placeholder="$t('model-qr.optional')" />
  </FormItem>
  <div class="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
    <FormItem :label="$t('model-qr.poNumber')">
      <Input v-model:value="po" :disabled="disabled" :maxlength="128" allow-clear
        :aria-label="$t('model-qr.poNumber')" :placeholder="$t('model-qr.optional')" />
    </FormItem>
    <FormItem :label="$t('model-qr.snCode')">
      <Input v-model:value="sn" :disabled="disabled" :maxlength="128" allow-clear
        :aria-label="$t('model-qr.snCode')" :placeholder="$t('model-qr.optional')" />
    </FormItem>
  </div>
</template>
