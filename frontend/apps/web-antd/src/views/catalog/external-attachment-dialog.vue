<script lang="ts" setup>
import type { BatchAttachment } from '#/api/core/files';

import { computed, ref, watch } from 'vue';

import { Form, FormItem, Input, Modal } from 'ant-design-vue';

import { externalFileUrl } from '#/api/core/files';
import { $t } from '#/locales';

const open = defineModel<boolean>('open', { required: true });
const emit = defineEmits<{ add: [attachment: BatchAttachment] }>();
const source = ref('');
const name = ref('');
const url = computed(() => externalFileUrl(source.value));

watch(open, (value) => {
  if (value) {
    source.value = '';
    name.value = '';
  }
});

function add() {
  if (!url.value || !name.value.trim()) return;
  emit('add', {
    available: true,
    category_name: null,
    description: '',
    display_name: name.value.trim(),
    external_url: url.value,
    file_id: null,
    media_type: null,
    original_filename: '',
    role: 'report',
    slot_key: crypto.randomUUID(),
    version_label: null,
    version_no: null,
    visible: true,
  });
  open.value = false;
}
</script>

<template>
  <Modal
    v-model:open="open"
    :title="$t('files.externalLink')"
    :ok-text="$t('attachments.selectFile')"
    :ok-button-props="{ disabled: !url || !name.trim() }"
    :z-index="1170"
    centered
    @ok="add"
  >
    <Form layout="vertical" @finish="add">
      <FormItem :label="$t('files.displayName')" required>
        <Input v-model:value="name" :maxlength="160" />
      </FormItem>
      <FormItem
        :label="$t('files.externalLink')"
        :validate-status="source && !url ? 'error' : undefined"
        :help="source && !url ? $t('files.invalidExternalLink') : undefined"
        required
      >
        <Input
          v-model:value="source"
          :maxlength="2048"
          :placeholder="$t('files.externalLinkPlaceholder')"
        />
      </FormItem>
    </Form>
  </Modal>
</template>
