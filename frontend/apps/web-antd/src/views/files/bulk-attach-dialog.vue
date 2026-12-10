<script lang="ts" setup>
import type { FileBrandGrant } from '#/api/core/files';

import { computed, ref, watch } from 'vue';

import { Alert, Form, FormItem, Modal, Select, message } from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { libraryApi } from '#/api/core/files';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { useCatalogLoad, useTableSearch } from '../catalog/catalog-state';

const props = defineProps<{
  fileId: string;
  displayName: string;
  versionId: string;
}>();
const open = defineModel<boolean>('open', { required: true });
const emit = defineEmits<{ saved: [] }>();
const brandId = ref<string>();
const batchIds = ref<string[]>([]);
const selectedNames = new Map<string, string>();
const search = ref('');
const query = ref('');
const busy = ref(false);
const error = ref('');
const slotKey = ref('');
const grants = useCatalogLoad(
  computed(() =>
    open.value ? ([props.fileId, props.versionId] as const) : undefined,
  ),
  ([file, version], signal) => libraryApi.grants(file, version, signal),
);
const grantOptions = computed(() =>
  (grants.data.value?.items ?? []).map((item) => ({
    label: item.brand_name,
    value: item.brand_id,
  })),
);
const chosenGrant = computed<FileBrandGrant | undefined>(() =>
  grants.data.value?.items.find((item) => item.brand_id === brandId.value),
);
const result = useCatalogLoad(
  computed(() =>
    open.value && brandId.value
      ? { brand: brandId.value, q: query.value }
      : undefined,
  ),
  ({ brand, q }, signal) =>
    catalogApi.batches(brand, { page: 1, page_size: 50, q }, signal),
);
const { schedule } = useTableSearch(() => (query.value = search.value.trim()));
const batches = computed(() => {
  const options = new Map(
    batchIds.value.map((id) => [
      id,
      { label: selectedNames.get(id) ?? id, value: id, disabled: false },
    ]),
  );
  for (const item of result.data.value?.items ?? []) {
    const label = [item.brand_model, item.batch_code, item.manufacture_month]
      .filter(Boolean)
      .join(' · ');
    options.set(item.id, {
      label,
      value: item.id,
      disabled: item.draft_state === 'pending_review',
    });
  }
  return [...options.values()];
});

watch(open, (value) => {
  if (value) {
    brandId.value = undefined;
    slotKey.value = crypto.randomUUID();
  }
  error.value = '';
});
watch(brandId, () => {
  batchIds.value = [];
  selectedNames.clear();
  query.value = '';
  search.value = '';
});

function searchBatches(text: string) {
  search.value = text;
  schedule();
}

function chooseBatches(value: unknown) {
  if (!Array.isArray(value)) return;
  const chosen = value
    .filter((id): id is string => typeof id === 'string')
    .slice(0, 100);
  for (const id of chosen) {
    const option = batches.value.find((item) => item.value === id);
    if (option) selectedNames.set(id, option.label);
  }
  batchIds.value = chosen;
}

async function save() {
  const grant = chosenGrant.value;
  if (!grant || !batchIds.value.length || busy.value) return;
  error.value = '';
  busy.value = true;
  try {
    await libraryApi.bulkAttach(grant.brand_id, batchIds.value, [
      {
        description: '',
        display_name: props.displayName,
        file_version_id: props.versionId,
        grant_id: grant.id,
        slot_key: slotKey.value,
        visible: true,
      },
    ]);
    open.value = false;
    emit('saved');
    message.success($t('files.bulkAttachSuccess'));
  } catch (reason) {
    error.value = getApiMessage(reason, $t('catalog.saveFailed'));
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <Modal
    v-model:open="open"
    :title="$t('files.bulkAttach')"
    :ok-text="$t('files.save')"
    :ok-button-props="{ disabled: !chosenGrant || !batchIds.length }"
    :confirm-loading="busy"
    :closable="!busy"
    :keyboard="!busy"
    :mask-closable="!busy"
    centered
    @ok="save"
  >
    <Alert
      v-if="error || grants.error.value || result.error.value"
      :message="error || grants.error.value || result.error.value"
      type="error"
      class="mb-3"
      show-icon
    />
    <Form layout="vertical" :disabled="busy">
      <FormItem :label="$t('files.brand')" required>
        <Select
          v-model:value="brandId"
          :loading="grants.loading.value"
          :options="grantOptions"
        />
      </FormItem>
      <FormItem :label="$t('files.selectBatches')" required>
        <Select
          :value="batchIds"
          :options="batches"
          :disabled="!brandId"
          :loading="result.loading.value"
          :filter-option="false"
          mode="multiple"
          show-search
          allow-clear
          @search="searchBatches"
          @update:value="chooseBatches"
        />
      </FormItem>
    </Form>
  </Modal>
</template>
