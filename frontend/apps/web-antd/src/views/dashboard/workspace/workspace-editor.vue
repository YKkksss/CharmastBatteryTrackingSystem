<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';

import { computed, onBeforeUnmount, reactive, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Plus, Settings } from '@vben/icons';

import {
  Alert,
  Button,
  Form,
  FormItem,
  Input,
  message,
  Textarea,
} from 'ant-design-vue';

import { createBrandApi, getBrandApi, updateBrandApi } from '#/api/core/brands';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { $t } from '#/locales';

const props = defineProps<{
  brand?: BrandWorkspace | undefined;
  mode: 'create' | 'edit';
}>();
const emit = defineEmits<{ saved: [brand: BrandWorkspace, select: boolean] }>();

const fields = reactive({ code: '', description: '', internalName: '' });
const editing = shallowRef<BrandWorkspace>();
const error = ref('');
const loading = ref(false);
const saving = ref(false);
const needsReload = ref(false);
const fieldPrefix = computed(() => `brand-workspace-${props.mode}`);
const title = computed(() =>
  $t(
    props.mode === 'edit'
      ? 'page.brand.editWorkspace'
      : 'page.brand.addWorkspace',
  ),
);
let readController: AbortController | undefined;
let pendingCreate: { key: string; payload: string } | undefined;

const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onConfirm: save,
  onOpenChange(open) {
    if (!open) readController?.abort();
  },
});

onBeforeUnmount(() => readController?.abort());

function fillFields(brand?: BrandWorkspace) {
  fields.code = brand?.code ?? '';
  fields.description = brand?.description ?? '';
  fields.internalName = brand?.internal_name ?? '';
}

function openEditor(brand?: BrandWorkspace) {
  editing.value = brand;
  error.value = '';
  loading.value = false;
  needsReload.value = false;
  pendingCreate = undefined;
  fillFields(brand);
  modalApi.open();
  if (brand) void reload();
}

async function reload() {
  const current = editing.value;
  if (!current) return;
  readController?.abort();
  const controller = new AbortController();
  readController = controller;
  loading.value = true;
  error.value = '';
  try {
    const brand = await getBrandApi(current.id, controller.signal);
    if (controller.signal.aborted) return;
    editing.value = brand;
    fillFields(brand);
    emit('saved', brand, false);
    needsReload.value = false;
  } catch (reason) {
    if (controller.signal.aborted) return;
    needsReload.value = true;
    error.value = getApiMessage(reason, $t('page.brand.loadFailed'));
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}

async function save() {
  if (saving.value || loading.value || needsReload.value) return;
  const current = editing.value;
  const values = {
    description: fields.description.trim() || null,
    internal_name: fields.internalName.trim(),
  };
  const code = fields.code.trim();
  if (!values.internal_name) {
    error.value = $t('page.brand.nameRequired');
    return;
  }
  if (!current && !/^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/.test(code)) {
    error.value = $t('page.brand.codeRule');
    return;
  }

  saving.value = true;
  error.value = '';
  let updated: BrandWorkspace;
  try {
    if (current) {
      updated = await updateBrandApi(current.id, values, current.version);
    } else {
      const input = { ...values, code };
      const payload = JSON.stringify(input);
      if (pendingCreate?.payload !== payload) {
        pendingCreate = { key: crypto.randomUUID(), payload };
      }
      updated = await createBrandApi(input, pendingCreate.key);
    }
  } catch (reason) {
    needsReload.value = getHttpStatus(reason) === 412;
    error.value = needsReload.value
      ? $t('page.brand.stale')
      : getApiMessage(reason, $t('page.brand.saveFailed'));
    return;
  } finally {
    saving.value = false;
  }

  emit('saved', updated, !current);
  message.success($t('page.brand.saved'));
  modalApi.close();
}
</script>

<template>
  <Button v-if="props.mode === 'create'" type="primary" @click="openEditor()">
    <template #icon><Plus class="size-4" /></template>
    {{ $t('page.brand.addWorkspace') }}
  </Button>
  <Button
    v-else-if="props.brand?.status === 'active'"
    @click="openEditor(props.brand)"
  >
    <template #icon><Settings class="size-4" /></template>
    {{ $t('page.brand.editWorkspace') }}
  </Button>
  <Modal
    class="w-[560px]"
    animation-type="scale"
    centered
    open-auto-focus
    :fullscreen-button="false"
    :z-index="1000"
    :confirm-text="$t('page.brand.save')"
    content-class="px-5 py-5 sm:px-6"
    :loading="loading"
    :show-confirm-button="!loading && !needsReload"
    :submitting="saving"
    :title="title"
  >
    <Alert v-if="error" class="mb-4" :message="error" show-icon type="error">
      <template v-if="needsReload" #action>
        <Button size="small" @click="reload">{{
          $t('page.brand.reload')
        }}</Button>
      </template>
    </Alert>
    <Form
      :disabled="loading || saving || needsReload"
      layout="vertical"
      @finish="save"
    >
      <FormItem
        :extra="editing ? undefined : $t('page.brand.codeRule')"
        :html-for="`${fieldPrefix}-code`"
        :label="$t('page.brand.code')"
        :required="!editing"
      >
        <Input
          :id="`${fieldPrefix}-code`"
          v-model:value="fields.code"
          :maxlength="64"
          :readonly="Boolean(editing)"
        />
      </FormItem>
      <FormItem
        :html-for="`${fieldPrefix}-name`"
        :label="$t('page.brand.workspaceName')"
        required
      >
        <Input
          :id="`${fieldPrefix}-name`"
          v-model:value="fields.internalName"
          :maxlength="120"
        />
      </FormItem>
      <FormItem
        :html-for="`${fieldPrefix}-description`"
        :label="$t('page.brand.description')"
      >
        <Textarea
          :id="`${fieldPrefix}-description`"
          v-model:value="fields.description"
          :maxlength="2000"
          :rows="4"
          show-count
        />
      </FormItem>
    </Form>
  </Modal>
</template>
