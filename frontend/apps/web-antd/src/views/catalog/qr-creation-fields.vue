<script setup lang="ts">
import type { CopyOption, QrCreation } from '#/api/core/model-qr';

import { computed, ref, watch } from 'vue';

import { Alert, FormItem, Input, Radio, RadioGroup, Select, Spin } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { $t } from '#/locales';

const props = defineProps<{ brand?: string; model?: string; disabled: boolean }>();
const name = ref('');
const reuse = ref(false);
const options = ref<CopyOption[]>([]);
const selected = ref<string>();
const live = ref(false);
const loading = ref(false);
const error = ref(false);
const choices = computed(() => options.value.filter((row) => row.draft_version || row.release_id));
const row = computed(() => choices.value.find((x) => x.qr_id === selected.value));
const duplicate = computed(() => options.value.some((x) => x.qr_name.toLowerCase() === name.value.trim().toLowerCase()));
watch(() => [props.brand, props.model], async (_, __, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  options.value = [];
  selected.value = undefined;
  reuse.value = loading.value = error.value = false;
  if (!props.brand || !props.model) return;
  loading.value = true;
  try {
    const result = await modelQrApi.copyOptions(props.brand, props.model);
    if (current) options.value = result;
  } catch {
    if (current) error.value = true;
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true });
watch(row, (value) => { live.value = !!value?.release_id; });
const input = computed<QrCreation | undefined>(() => {
  const qr_name = name.value.trim();
  if (!qr_name || duplicate.value || loading.value || error.value || !props.model) return;
  if (!reuse.value) return { qr_name };
  const item = row.value;
  if (!item) return;
  const version = live.value ? item.published_version : item.draft_version;
  if (!version) return;
  return { qr_name, source: { qr_id: item.qr_id, version, release_id: live.value ? item.release_id ?? undefined : undefined } };
});
defineExpose({ input });
</script>

<template>
  <FormItem required :label="$t('model-qr.name')" :validate-status="duplicate ? 'error' : undefined"
    :help="duplicate ? $t('model-qr.duplicate') : undefined">
    <Input v-model:value="name" :disabled="disabled" :maxlength="50" show-count
      :placeholder="$t('model-qr.nameHint')" />
  </FormItem>
  <Spin v-if="loading" class="mb-4" />
  <Alert v-else-if="error" type="error" show-icon :message="$t('model-qr.optionError')" />
  <template v-else-if="choices.length">
    <FormItem :label="$t('model-qr.source')">
      <RadioGroup v-model:value="reuse" :disabled="disabled" class="flex flex-wrap gap-2">
        <Radio :value="false">{{ $t('model-qr.defaultSource') }}</Radio>
        <Radio :value="true">{{ $t('model-qr.reuse') }}</Radio>
      </RadioGroup>
    </FormItem>
    <template v-if="reuse">
      <FormItem required :label="$t('model-qr.sourceName')">
        <Select v-model:value="selected" show-search option-filter-prop="label" :disabled="disabled"
          :placeholder="$t('model-qr.selectName')"
          :options="choices.map(x => ({ value: x.qr_id, label: x.qr_name }))" />
      </FormItem>
      <FormItem v-if="row" :label="$t('model-qr.versionChoice')">
        <RadioGroup v-model:value="live" :disabled="disabled">
          <Radio v-if="row.release_id" :value="true">{{ $t('model-qr.liveVersion') }}</Radio>
          <Radio v-if="row.draft_version" :value="false">{{ $t('model-qr.savedDraft') }}</Radio>
        </RadioGroup>
      </FormItem>
    </template>
  </template>
  <Alert v-if="!error" show-icon type="info" class="mt-2 leading-6" :message="$t('model-qr.copyHint')" />
</template>
