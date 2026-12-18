<script setup lang="ts">
import type { ModelQr } from '#/api/core/model-qr';

import { ref } from 'vue';

import { SquarePen } from '@vben/icons';
import { Button, Form, FormItem, Input, Modal, Tooltip, message } from 'ant-design-vue';

import { modelQrApi } from '#/api/core/model-qr';
import { $t } from '#/locales';

const props = defineProps<{ qr: ModelQr; editable: boolean }>();
const emit = defineEmits<{ saved: [] }>();
const open = ref(false);
const saving = ref(false);
const name = ref('');
const previous = ref('');
async function save() {
  if (!name.value.trim() || saving.value) return;
  saving.value = true;
  try {
    const { brand_id, model_id } = props.qr;
    await modelQrApi.rename(brand_id, model_id, { ...props.qr, qr_name: previous.value }, name.value.trim());
    open.value = false;
    emit('saved');
  } catch (error) {
    message.error(error instanceof Error ? error.message : $t('model-qr.renameFailed'));
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="flex items-center justify-center gap-1 text-center">
    <span class="min-w-0 break-all font-medium">{{ qr.qr_name }}</span>
    <Tooltip v-if="editable" :title="$t('model-qr.rename')">
      <Button size="small" type="link" :aria-label="$t('model-qr.rename')"
        @click="previous = name = qr.qr_name; open = true">
        <SquarePen class="size-4" />
      </Button>
    </Tooltip>
  </div>
  <Modal v-model:open="open" centered :title="$t('model-qr.rename')" :confirm-loading="saving"
    :ok-button-props="{ disabled: !name.trim() || name.trim() === previous }" @ok="save">
    <Form layout="vertical" class="pt-4">
      <FormItem required :label="$t('model-qr.name')">
        <Input v-model:value="name" show-count :maxlength="50" :disabled="saving" />
      </FormItem>
    </Form>
  </Modal>
</template>
