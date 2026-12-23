<script setup lang="ts">
import type { ModelQr } from '#/api/core/model-qr';

import { computed, ref, shallowRef, useTemplateRef } from 'vue';

import { SquarePen } from '@vben/icons';
import { Button, Form, FormItem, Input, Modal, Tooltip, message } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import QrBasicFields from './qr-basic-fields.vue';

const props = defineProps<{
  buttonOnly?: boolean;
  editable: boolean;
  modelName: string;
  qr: ModelQr;
}>();
const emit = defineEmits<{ saved: [] }>();
const open = ref(false);
const saving = ref(false);
const previous = shallowRef<ModelQr>();
const basic = useTemplateRef<InstanceType<typeof QrBasicFields>>('basic');
const changed = computed((): boolean => {
  const before = previous.value;
  const fields = basic.value?.input;
  if (!before || !fields || !props.editable) return false;
  return fields.qr_name !== before.qr_name
    || fields.requested_quantity !== before.requested_quantity
    || fields.po_number !== before.po_number
    || fields.sn_code !== before.sn_code;
});

function show() {
  previous.value = { ...props.qr };
  open.value = true;
}

async function save() {
  const fields = basic.value?.input;
  if (!previous.value || !fields || !changed.value || saving.value) return;
  saving.value = true;
  try {
    await modelQrApi.updateBasicInfo(previous.value, fields);
    open.value = false;
    emit('saved');
  } catch (error) {
    message.error(getApiMessage(error, $t('model-qr.editBasicFailed')));
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <template v-if="buttonOnly">
    <Button v-if="editable" size="small" type="link" @click="show">
      <template #icon><SquarePen class="size-4" /></template>
      {{ $t('model-qr.edit') }}
    </Button>
  </template>
  <div v-else class="flex items-center justify-center gap-1 text-center">
    <span class="min-w-0 break-all font-medium">{{ qr.qr_name }}</span>
    <Tooltip v-if="editable" :title="$t('model-qr.editBasic')">
      <Button size="small" type="link" :aria-label="$t('model-qr.editBasic')" @click="show">
        <SquarePen class="size-4" />
      </Button>
    </Tooltip>
  </div>
  <Modal v-model:open="open" centered :width="540" :z-index="1080"
    :title="$t('model-qr.editBasic')" :confirm-loading="saving"
    :closable="!saving" :mask-closable="!saving" :keyboard="!saving"
    :cancel-button-props="{ disabled: saving }" :ok-text="$t('catalog.save')"
    :ok-button-props="{ disabled: !changed }" @ok="save">
    <Form v-if="open" layout="vertical" class="max-h-[65dvh] overflow-y-auto px-1 pt-4" @finish="save">
      <FormItem :label="$t('catalog.brandModel')">
        <Input :value="modelName" readonly />
      </FormItem>
      <QrBasicFields ref="basic" :initial="previous" :disabled="saving" />
    </Form>
  </Modal>
</template>
