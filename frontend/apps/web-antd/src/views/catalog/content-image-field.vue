<script lang="ts" setup>
import type {
  AuthorizedFileVersion,
  BatchAttachment,
  LibraryFile,
} from '#/api/core/files';

import { computed, ref } from 'vue';

import { FolderOpen, Trash2, Upload } from '@vben/icons';
import { Alert, Button, Modal, Select, Space, Tag } from 'ant-design-vue';

import { attachmentContentUrl, fileThumbnailUrl } from '#/api/core/files';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import UploadDialog from '#/views/files/upload-dialog.vue';

import AttachmentLibraryPicker from './attachment-library-picker.vue';
import { attachmentFromLibrary } from './content-attachment-role';

const props = defineProps<{
  brandId: string;
  disabled: boolean;
  legacyImages?: BatchAttachment[];
}>();
const slot = defineModel<string | undefined>();
const attachments = defineModel<BatchAttachment[]>('attachments', {
  required: true,
});
const { allows, allowsPage } = useStaffPermissions();
const canUseLibrary = computed(() => allowsPage('page.files'));
const canUpload = computed(() => canUseLibrary.value && allows('file.upload'));
const choosing = ref(false);
const uploading = ref(false);
const error = ref('');
const current = computed(() =>
  attachments.value.find(({ slot_key }) => slot_key === slot.value),
);
const link = computed(() =>
  current.value && canUseLibrary.value
    ? attachmentContentUrl(current.value)
    : undefined,
);
const thumbnail = computed(() => {
  const image = current.value;
  return image?.available &&
    image.file_id &&
    image.file_version_id &&
    link.value
    ? fileThumbnailUrl(image.file_id, image.file_version_id)
    : undefined;
});
const legacyOptions = computed(() =>
  (props.legacyImages ?? []).map((item) => ({
    value: item.slot_key,
    label: item.display_name || item.original_filename,
  })),
);

function openPicker() {
  error.value = '';
  choosing.value = true;
}

function choose(file: LibraryFile, version: AuthorizedFileVersion) {
  if (props.disabled) return;
  if (!version.media_type.startsWith('image/')) {
    error.value = $t('content-editor.imageFilesOnly');
    return;
  }
  const previous = current.value;
  if (!previous && attachments.value.length >= 100) {
    error.value = $t('content-editor.fileLimit');
    return;
  }
  const item = attachmentFromLibrary(file, version, 'symbol', previous);
  attachments.value = previous
    ? attachments.value.map((entry) =>
        entry.slot_key === previous.slot_key ? item : entry,
      )
    : [...attachments.value, item];
  slot.value = item.slot_key;
  choosing.value = false;
}

function remove() {
  const removed = slot.value;
  slot.value = undefined;
  attachments.value = attachments.value.filter(
    (item) => item.slot_key !== removed,
  );
}
</script>

<template>
  <div class="grid min-w-0 gap-2">
    <div v-if="current" class="flex min-w-0 items-center gap-2">
      <img
        v-if="thumbnail"
        :src="thumbnail"
        alt=""
        class="size-10 shrink-0 rounded border border-border object-contain"
      />
      <a
        v-if="link"
        :href="link"
        class="break-all text-primary"
        target="_blank"
        rel="noopener noreferrer"
        >{{ current.display_name }}</a
      >
      <span v-else class="break-all">{{ current.display_name }}</span>
      <Tag v-if="!current.available" color="red">
        {{ $t('attachments.unavailable') }}
      </Tag>
    </div>
    <Space v-if="!disabled" wrap>
      <Button v-if="canUseLibrary" size="small" @click="openPicker">
        <template #icon
          ><FolderOpen aria-hidden="true" class="size-4"
        /></template>
        {{
          $t(current ? 'attachments.replace' : 'content-editor.addAttachment')
        }}
      </Button>
      <Button v-if="canUpload" size="small" @click="uploading = true">
        <template #icon><Upload aria-hidden="true" class="size-4" /></template>
        {{ $t('content-editor.upload') }}
      </Button>
      <Button v-if="slot" size="small" danger @click="remove">
        <template #icon><Trash2 aria-hidden="true" class="size-4" /></template>
        {{ $t('content-editor.remove') }}
      </Button>
    </Space>
    <Select
      v-if="!disabled && !slot && legacyOptions.length"
      :options="legacyOptions"
      :placeholder="$t('content-editor.useExistingImage')"
      :aria-label="$t('content-editor.useExistingImage')"
      @update:value="slot = String($event)"
    />
  </div>
  <Modal
    v-if="choosing"
    v-model:open="choosing"
    :title="$t('content-editor.addAttachment')"
    width="min(960px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '66dvh', overflowY: 'auto' }"
    :footer="null"
    :z-index="1150"
    destroy-on-close
  >
    <Alert
      v-if="error"
      :message="error"
      type="warning"
      class="mb-3"
      show-icon
    />
    <AttachmentLibraryPicker
      :brand-id="brandId"
      :disabled="disabled"
      @select="choose"
    />
  </Modal>
  <UploadDialog
    v-if="uploading"
    v-model:open="uploading"
    :z-index="1160"
    image-only
    @saved="openPicker"
  />
</template>
