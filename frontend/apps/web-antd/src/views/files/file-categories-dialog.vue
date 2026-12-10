<script lang="ts" setup>
import type { FileCategory } from '#/api/core/files';

import { computed, reactive, ref, watch } from 'vue';

import {
  Alert,
  Button,
  Form,
  FormItem,
  Input,
  InputNumber,
  Modal,
  Switch,
  Table,
} from 'ant-design-vue';

import { libraryApi } from '#/api/core/files';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import { useCatalogLoad } from '../catalog/catalog-state';

const open = defineModel<boolean>('open', { required: true });
const emit = defineEmits<{ changed: [] }>();
const page = ref(1);
const pageSize = ref(10);
const editing = ref<string>();
const working = ref(false);
const error = ref('');
const form = reactive({ display_name: '', is_active: true, sort_order: 0 });
const result = useCatalogLoad(
  computed(() =>
    open.value ? { page: page.value, size: pageSize.value } : undefined,
  ),
  ({ page, size }, signal) => libraryApi.categories(signal, null, page, size),
);
const columns = computed(() => [
  { title: $t('files.category'), dataIndex: 'display_name' },
  { title: $t('files.sortOrder'), dataIndex: 'sort_order', width: 110 },
  { title: $t('files.active'), key: 'status', width: 100 },
  { title: $t('files.actions'), key: 'actions', width: 100 },
]);

function edit(item?: FileCategory) {
  editing.value = item?.id;
  form.display_name = item?.display_name ?? '';
  form.is_active = item?.is_active ?? true;
  form.sort_order = item?.sort_order ?? 0;
  error.value = '';
}

watch(open, (value) => {
  if (!value) return;
  page.value = 1;
  edit();
});

async function save() {
  if (!form.display_name.trim() || working.value) return;
  working.value = true;
  error.value = '';
  try {
    const body = { ...form, display_name: form.display_name.trim() };
    if (editing.value) await libraryApi.updateCategory(editing.value, body);
    else
      await libraryApi.createCategory({
        display_name: body.display_name,
        sort_order: body.sort_order,
      });
    edit();
    result.reload();
    emit('changed');
  } catch (reason) {
    error.value = getApiMessage(reason, $t('catalog.saveFailed'));
  } finally {
    working.value = false;
  }
}
</script>

<template>
  <Modal
    v-model:open="open"
    :title="$t('files.manageCategories')"
    :footer="null"
    :closable="!working"
    :keyboard="!working"
    :mask-closable="!working"
    width="min(740px, calc(100vw - 32px))"
    centered
  >
    <Alert
      v-if="error || result.error.value"
      :message="error || result.error.value"
      class="mb-3"
      type="error"
      show-icon
    />
    <Table
      :columns="columns"
      :data-source="result.data.value?.items ?? []"
      :pagination="false"
      :loading="result.loading.value"
      :scroll="{ x: 490 }"
      row-key="id"
      size="small"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'status'">
          {{ $t(record.is_active ? 'files.active' : 'files.inactive') }}
        </template>
        <Button
          v-if="column.key === 'actions'"
          type="link"
          :disabled="working"
          @click="edit(record as FileCategory)"
        >
          {{ $t('files.edit') }}
        </Button>
      </template>
    </Table>
    <CatalogPagination
      v-if="result.data.value"
      :current="page"
      :page-size="pageSize"
      :total="result.data.value.total"
      @change="
        (next, size) => {
          page = next;
          pageSize = size;
        }
      "
    />
    <Form
      class="mt-4 border-t border-border pt-4"
      layout="vertical"
      :disabled="working"
      @finish="save"
    >
      <div class="grid gap-2 sm:grid-cols-3">
        <FormItem :label="$t('files.displayName')" required>
          <Input v-model:value="form.display_name" :maxlength="120" />
        </FormItem>
        <FormItem :label="$t('files.sortOrder')">
          <InputNumber
            :value="form.sort_order"
            :min="0"
            :max="2147483647"
            :precision="0"
            @update:value="(value) => (form.sort_order = Number(value ?? 0))"
          />
        </FormItem>
        <FormItem :label="$t('files.active')">
          <Switch v-model:checked="form.is_active" :disabled="!editing" />
        </FormItem>
      </div>
      <div class="flex gap-2">
        <Button
          html-type="submit"
          type="primary"
          :loading="working"
          :disabled="!form.display_name.trim()"
        >
          {{ $t(editing ? 'files.save' : 'files.createCategory') }}
        </Button>
        <Button v-if="editing" @click="edit()">{{ $t('files.cancel') }}</Button>
      </div>
    </Form>
  </Modal>
</template>
