<script lang="ts" setup>
import type { ModelQrOutputSize } from '#/api/core/model-qr';

import { Select } from 'ant-design-vue';

import { modelQrOutputSizes } from '#/api/core/model-qr';
import { $t } from '#/locales';

const size = defineModel<ModelQrOutputSize>({ required: true });
const options = modelQrOutputSizes.map((value) => ({
  label: `${value} × ${value} mm`,
  value,
}));
</script>

<template>
  <div class="space-y-2 pb-2 pt-1">
    <div class="text-sm font-medium">{{ $t('model-qr.outputSize') }}</div>
    <Select
      v-model:value="size"
      class="w-full"
      :options="options"
      :dropdown-style="{ zIndex: 1120 }"
      :aria-label="$t('model-qr.outputSize')"
    />
    <div class="text-xs leading-5 text-muted-foreground">
      {{ $t('model-qr.outputSizeHint', { outer: Number(size) + 2 }) }}
    </div>
  </div>
</template>
