<script lang="ts" setup>
import type { FileCategory } from '#/api/core/files';

import { computed, reactive, ref } from 'vue';

import { useVbenDrawer } from '@vben/common-ui';
import { Plus, SquarePen } from '@vben/icons';

import {
  Alert,
  Button,
  Form,
  FormItem,
  Input,
  InputNumber,
  message,
  Modal,
  Switch,
  Table,
  Tag,
} from 'ant-design-vue';

import { libraryApi } from '#/api/core/files';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import { useCatalogLoad } from '../catalog/catalog-state';

const emit = defineEmits<{ changed: [] }>();
const visible = ref(false);
const editorOpen = ref(false);
const [Drawer, drawerApi] = useVbenDrawer({
  onBeforeClose: () => !editorOpen.value,
  onOpenChange(value) {
    visible.value = value;
  },
});
const page = ref(1);
const pageSize = ref(10);
const editing = ref<string>();
const working = ref(false);
const error = ref('');
const form = reactive({ display_name: '', is_active: true, sort_order: 0 });
const result = useCatalogLoad(
  computed(() =>
    visible.value ? { page: page.value, size: pageSize.value } : undefined,
  ),
  ({ page, size }, signal) => libraryApi.categories(signal, null, page, size),
);
const columns = computed(() => [
  { title: $t('files.category'), dataIndex: 'display_name' },
  { title: $t('files.sortOrder'), dataIndex: 'sort_order', width: 66 },
  { title: $t('catalog.status'), key: 'status', width: 72 },
  { title: $t('files.actions'), key: 'actions', width: 88 },
]);

function edit(item?: FileCategory) {
  editing.value = item?.id;
  form.display_name = item?.display_name ?? '';
  form.is_active = item?.is_active ?? true;
  form.sort_order = item?.sort_order ?? 0;
  error.value = '';
  editorOpen.value = true;
}

function open() {
  page.value = 1;
  drawerApi.open();
}

defineExpose({ open });

async function save() {
  if (!editorOpen.value || !form.display_name.trim() || working.value) return;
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
    editorOpen.value = false;
    message.success($t('catalog.saved'));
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
  <Drawer
    class="w-[760px] max-w-full"
    placement="right"
    close-icon-placement="right"
    open-auto-focus
    :show-confirm-button="false"
    :close-on-press-escape="!editorOpen"
    :z-index="990"
    :cancel-text="$t('files.close')"
    content-class="p-4 sm:px-6"
    :title="$t('files.manageCategories')"
  >
    <div class="mb-4 flex">
      <Button type="primary" @click="edit()">
        <template #icon><Plus class="size-4" /></template>
        {{ $t('files.createCategory') }}
      </Button>
    </div>
    <Alert
      v-if="result.error.value"
      :message="result.error.value"
      class="mb-3"
      type="error"
      show-icon
    />
    <div class="overflow-hidden rounded-lg border border-border">
      <Table
        :columns="columns"
        :data-source="result.data.value?.items ?? []"
        :pagination="false"
        :loading="result.loading.value"
        table-layout="fixed"
        row-key="id"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <span v-if="column.dataIndex === 'display_name'" class="break-all">{{
            record.display_name
          }}</span>
          <Tag
            v-else-if="column.key === 'status'"
            class="!m-0"
            :color="record.is_active ? 'success' : undefined"
          >
            {{ $t(record.is_active ? 'files.active' : 'files.inactive') }}
          </Tag>
          <Button
            v-else-if="column.key === 'actions'"
            type="link"
            size="small"
            :disabled="working"
            @click="edit(record as FileCategory)"
          >
            <template #icon><SquarePen class="size-4" /></template>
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
    </div>
  </Drawer>
  <Modal
    :open="editorOpen"
    :title="$t(editing ? 'files.editCategory' : 'files.createCategory')"
    :closable="!working"
    :keyboard="!working"
    :mask-closable="!working"
    :confirm-loading="working"
    :ok-button-props="{ disabled: !form.display_name.trim() }"
    :cancel-button-props="{ disabled: working }"
    :ok-text="$t(editing ? 'files.save' : 'files.createCategory')"
    :cancel-text="$t('files.cancel')"
    :width="460"
    centered
    destroy-on-close
    @ok="save"
    @cancel="editorOpen = false"
  >
    <Alert v-if="error" :message="error" class="mb-3" type="error" show-icon />
    <Form class="pt-3" layout="vertical" :disabled="working" @finish="save">
      <FormItem
        :label="$t('files.displayName')"
        html-for="category-name"
        required
      >
        <Input
          id="category-name"
          v-model:value="form.display_name"
          :maxlength="120"
          @press-enter.prevent="save"
        />
      </FormItem>
      <div class="grid gap-6" :class="{ 'grid-cols-2': editing }">
        <FormItem :label="$t('files.sortOrder')" html-for="category-order">
          <InputNumber
            id="category-order"
            class="!w-full"
            :value="form.sort_order"
            :min="0"
            :max="2147483647"
            :precision="0"
            @update:value="(value) => (form.sort_order = Number(value ?? 0))"
          />
        </FormItem>
        <FormItem
          v-if="editing"
          :label="$t('catalog.status')"
          html-for="category-active"
        >
          <Switch id="category-active" v-model:checked="form.is_active" />
          <span class="ml-2">{{
            $t(form.is_active ? 'files.active' : 'files.inactive')
          }}</span>
        </FormItem>
      </div>
    </Form>
  </Modal>
</template>
