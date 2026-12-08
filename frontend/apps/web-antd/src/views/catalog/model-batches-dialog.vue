<script lang="ts" setup>
import type { BatchUsage, CatalogBatch } from '#/api/core/catalog';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Plus, Trash2 } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import {
  Alert,
  Button,
  Card,
  DatePicker,
  Form,
  FormItem,
  Input,
  Select,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import BatchColorSelection from './batch-color-selection.vue';
import { ownerOptions } from './catalog-choices';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';

interface BatchRow {
  batchCode: string;
  id: string;
  manufactureMonth?: string;
  newColors: string[];
  ownerId?: string;
  usage: BatchUsage;
  variants: string[];
}

const props = defineProps<{
  brandId: string;
  modelId: string;
  modelName: string;
}>();
const emit = defineEmits<{ saved: [batches: CatalogBatch[]] }>();
const userStore = useUserStore();
const rows = ref<BatchRow[]>([]);
const { error, idempotencyKey, persist, reset, saving } = useCatalogEditor();
const owner = computed(() => {
  const user = userStore.userInfo;
  return user
    ? { label: user.realName || user.username, value: user.userId }
    : undefined;
});
const usageOptions = computed(() => [
  { label: $t('catalog.production'), value: 'production' },
  { label: $t('catalog.test'), value: 'test' },
]);

let baseline = '';
const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onClickOutside: () => dismissOutside(),
  onClosed() {
    rows.value = [];
    reset();
  },
  onConfirm: save,
});
const dismissOutside = useDialogDismiss({
  close: () => modalApi.close(),
  isBusy: () => saving.value,
  isDirty: () => JSON.stringify(rows.value) !== baseline,
});

function addRow() {
  rows.value.push({
    batchCode: '',
    id: crypto.randomUUID(),
    newColors: [],
    ownerId: owner.value?.value,
    usage: 'production',
    variants: [],
  });
}

function open() {
  rows.value = [];
  addRow();
  baseline = JSON.stringify(rows.value);
  reset();
  modalApi.open();
}

function removeRow(id: string) {
  if (rows.value.length > 1)
    rows.value = rows.value.filter((row) => row.id !== id);
}

async function save() {
  const existing = new Set<string>();
  for (const [index, row] of rows.value.entries()) {
    const code = row.batchCode;
    const month = row.manufactureMonth;
    if (
      (code && (code !== code.trim() || /[\p{Cc}\p{Cf}]/u.test(code))) ||
      (month && !/^\d{4}-(?:0[1-9]|1[0-2])$/.test(month))
    ) {
      error.value = $t('catalog.invalidBatchRow', { row: index + 1 });
      return;
    }
    if (code) {
      if (existing.has(code)) {
        error.value = $t('catalog.duplicateBatchRow', { row: index + 1 });
        return;
      }
      existing.add(code);
    }
  }
  const batches = rows.value.map((row) => ({
    batch_code: row.batchCode || null,
    manufacture_month: row.manufactureMonth || null,
    new_color_names: row.newColors,
    owner_id: row.ownerId ?? null,
    usage_class: row.usage,
    variant_ids: row.variants,
  }));
  const key = idempotencyKey({ batches, model: props.modelId });
  await persist(
    () =>
      catalogApi.createModelBatches(props.brandId, props.modelId, batches, key),
    ({ items }) => {
      void modalApi.close();
      emit('saved', items);
    },
  );
}

defineExpose({ open });
</script>

<template>
  <Modal
    :title="$t('catalog.createBatch')"
    :confirm-text="$t('catalog.saveDraft')"
    :submitting="saving"
    :z-index="1050"
    class="w-[min(720px,92vw)]"
    centered
  >
    <Form layout="vertical" class="grid gap-3" :disabled="saving">
      <strong class="break-words">{{ modelName }}</strong>
      <Alert v-if="error" :message="error" type="error" show-icon />
      <Card
        v-for="(row, index) in rows"
        :key="row.id"
        :title="$t('catalog.batchRow', { row: index + 1 })"
        size="small"
      >
        <template #extra>
          <Button
            v-if="rows.length > 1"
            :aria-label="$t('catalog.removeBatchRow', { row: index + 1 })"
            size="small"
            type="text"
            danger
            @click="removeRow(row.id)"
          >
            <template #icon><Trash2 class="size-4" /></template>
          </Button>
        </template>
        <div class="grid gap-x-3 sm:grid-cols-2">
          <FormItem
            :label="$t('catalog.batchCode')"
            :html-for="`code-${row.id}`"
          >
            <Input
              :id="`code-${row.id}`"
              v-model:value="row.batchCode"
              :maxlength="120"
            />
          </FormItem>
          <FormItem
            :label="$t('catalog.batchMonth')"
            :html-for="`month-${row.id}`"
          >
            <DatePicker
              :id="`month-${row.id}`"
              v-model:value="row.manufactureMonth"
              class="w-full"
              format="YYYY-MM"
              picker="month"
              value-format="YYYY-MM"
            />
          </FormItem>
          <FormItem
            :label="$t('catalog.batchColorOptional')"
            class="sm:col-span-2"
          >
            <BatchColorSelection
              v-model:added="row.newColors"
              v-model:selected="row.variants"
              :brand-id="brandId"
              :model-id="modelId"
              :disabled="saving"
            />
          </FormItem>
          <FormItem :label="$t('catalog.batchOwner')">
            <CatalogPicker
              v-model:value="row.ownerId"
              :initial="owner"
              :label="$t('catalog.batchOwner')"
              :load="ownerOptions"
              :scope="row.id"
            />
          </FormItem>
          <FormItem :label="$t('catalog.usage')" required>
            <Select v-model:value="row.usage" :options="usageOptions" />
          </FormItem>
        </div>
      </Card>
      <Button :disabled="rows.length >= 100" type="dashed" @click="addRow()">
        <template #icon><Plus class="size-4" /></template>
        {{ $t('catalog.addBatchRow') }}
      </Button>
    </Form>
  </Modal>
</template>
