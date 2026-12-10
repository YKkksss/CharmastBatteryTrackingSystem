<script lang="ts" setup>
import type {
  AuthorizedFileVersion,
  BatchAttachment,
  LibraryFile,
} from '#/api/core/files';
import type { ContentAttachmentRole } from './content-attachment-role';

import { computed, ref } from 'vue';

import {
  ArrowDown,
  ArrowRightLeft,
  ArrowUp,
  FolderOpen,
  Trash2,
  Upload,
} from '@vben/icons';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Form,
  FormItem,
  Input,
  Modal,
  Space,
  Tag,
} from 'ant-design-vue';

import { attachmentContentUrl, libraryApi } from '#/api/core/files';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import UploadDialog from '#/views/files/upload-dialog.vue';

import AttachmentLibraryPicker from './attachment-library-picker.vue';
import ExternalAttachmentDialog from './external-attachment-dialog.vue';
import { useCatalogLoad } from './catalog-state';
import { belongsToContentRole } from './content-attachment-role';

const props = defineProps<{
  brandId: string;
  brandName: string;
  disabled: boolean;
  role: ContentAttachmentRole;
}>();
const attachments = defineModel<BatchAttachment[]>({ required: true });
const { allows, allowsPage } = useStaffPermissions();
const canUseLibrary = computed(() => allowsPage('page.files'));
const choosing = ref(false);
const uploading = ref(false);
const addingExternal = ref(false);
const pickerVersion = ref(0);
const error = ref('');
const replacing = ref<string>();
const categories = useCatalogLoad(
  computed(() => (uploading.value ? props.brandId : undefined)),
  (_brand, signal) => libraryApi.categories(signal),
);
const items = computed(() =>
  attachments.value.filter((item) => belongsToContentRole(item, props.role)),
);

function openPicker(slot?: string) {
  replacing.value = slot;
  error.value = '';
  choosing.value = true;
}

function addExternal(item: BatchAttachment) {
  if (attachments.value.length >= 100) return;
  attachments.value = [...attachments.value, item];
}

function select(file: LibraryFile, version: AuthorizedFileVersion) {
  if (props.disabled) return;
  const type = version.media_type;
  if (
    (props.role === 'declaration' && type !== 'application/pdf') ||
    (['product_image', 'symbol'].includes(props.role) &&
      !type.startsWith('image/'))
  ) {
    error.value = $t('content-editor.fileMismatch');
    return;
  }
  const previous = attachments.value.find(
    (item) => item.slot_key === replacing.value,
  );
  if (!previous && attachments.value.length >= 100) {
    error.value = $t('content-editor.fileLimit');
    return;
  }
  const item: BatchAttachment = {
    available: true,
    role: props.role,
    category_name: file.category_name,
    description: previous?.description ?? '',
    display_name: previous?.display_name ?? file.display_name,
    file_id: file.id,
    file_version_id: version.id,
    grant_id: version.grant_id,
    media_type: version.media_type,
    original_filename: version.original_filename,
    slot_key: previous?.slot_key ?? crypto.randomUUID(),
    version_label: version.version_label,
    version_no: version.version_no,
    visible: previous?.visible ?? true,
  };
  attachments.value = previous
    ? attachments.value.map((entry) =>
        entry.slot_key === previous.slot_key ? item : entry,
      )
    : [...attachments.value, item];
  choosing.value = false;
}

function move(item: BatchAttachment, neighbor?: BatchAttachment) {
  if (!neighbor) return;
  attachments.value = attachments.value.map((entry) => {
    if (entry.slot_key === item.slot_key) return neighbor;
    if (entry.slot_key === neighbor.slot_key) return item;
    return entry;
  });
}
</script>

<template>
  <Card
    size="small"
    :title="$t(`content-editor.${role}`)"
    class="dialog-form-section"
  >
    <template #extra>
      <Space v-if="!disabled" wrap>
        <Button
          v-if="allows('file.upload')"
          size="small"
          @click="uploading = true"
          ><template #icon
            ><Upload aria-hidden="true" class="size-4"
          /></template>
          {{ $t('content-editor.upload') }}
        </Button>
        <Button v-if="canUseLibrary" size="small" @click="openPicker()"
          ><template #icon
            ><FolderOpen aria-hidden="true" class="size-4" /></template
          >{{ $t('content-editor.addAttachment') }}</Button
        >
        <Button
          v-if="role === 'report'"
          size="small"
          :disabled="attachments.length >= 100"
          @click="addingExternal = true"
        >
          {{ $t('files.externalLink') }}
        </Button>
      </Space>
    </template>
    <p v-if="!items.length" class="text-sm text-muted-foreground">
      {{ $t('attachments.empty') }}
    </p>
    <div v-else class="grid gap-4">
      <div
        v-for="(item, index) in items"
        :key="item.slot_key"
        class="rounded-lg border border-border p-4"
      >
        <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
          <Space wrap>
            <a
              v-if="
                item.external_url ||
                (canUseLibrary && item.file_id && item.file_version_id)
              "
              :href="attachmentContentUrl(item)"
              target="_blank"
              rel="noopener noreferrer"
              class="break-all text-primary"
            >
              {{ item.external_url || item.original_filename }}
            </a>
            <span v-else class="break-all">{{ item.original_filename }}</span>
            <Tag>{{
              item.external_url
                ? $t('files.sourceExternal')
                : item.version_label || `V${item.version_no}`
            }}</Tag>
            <Tag v-if="!item.available" color="red">{{
              $t('attachments.unavailable')
            }}</Tag>
          </Space>
          <Space v-if="!disabled" wrap>
            <Button
              size="small"
              :aria-label="$t('content-editor.moveUp')"
              :title="$t('content-editor.moveUp')"
              :disabled="index === 0"
              @click="move(item, items[index - 1])"
              ><template #icon
                ><ArrowUp aria-hidden="true" class="size-4" /></template
            ></Button>
            <Button
              size="small"
              :aria-label="$t('content-editor.moveDown')"
              :title="$t('content-editor.moveDown')"
              :disabled="index === items.length - 1"
              @click="move(item, items[index + 1])"
              ><template #icon
                ><ArrowDown aria-hidden="true" class="size-4" /></template
            ></Button>
            <Button
              v-if="canUseLibrary"
              size="small"
              @click="openPicker(item.slot_key)"
              ><template #icon
                ><ArrowRightLeft aria-hidden="true" class="size-4" /></template
              >{{ $t('attachments.replace') }}</Button
            >
            <Button
              size="small"
              danger
              @click="
                attachments = attachments.filter(
                  (entry) => entry.slot_key !== item.slot_key,
                )
              "
              ><template #icon
                ><Trash2 aria-hidden="true" class="size-4"
              /></template>
              {{ $t('content-editor.remove') }}
            </Button>
          </Space>
        </div>
        <Form
          layout="vertical"
          :disabled="disabled"
          class="dialog-form-fields sm:grid-cols-2"
        >
          <FormItem :label="$t('files.name')" required>
            <Input v-model:value="item.display_name" :maxlength="160" />
          </FormItem>
          <FormItem :label="$t('attachments.description')">
            <Input v-model:value="item.description" :maxlength="500" />
          </FormItem>
          <Checkbox v-model:checked="item.visible">{{
            $t('content-editor.visible')
          }}</Checkbox>
        </Form>
      </div>
    </div>
  </Card>
  <Modal
    v-if="canUseLibrary"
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
      show-icon
      class="mb-3"
    />
    <AttachmentLibraryPicker
      :key="pickerVersion"
      :brand-id="brandId"
      :disabled="disabled"
      :multiple="!replacing"
      @select="select"
      @select-many="
        (choices) => {
          for (const { file, version } of choices) select(file, version);
        }
      "
    />
  </Modal>
  <ExternalAttachmentDialog
    v-if="role === 'report'"
    v-model:open="addingExternal"
    @add="addExternal"
  />
  <UploadDialog
    v-if="allows('file.upload')"
    v-model:open="uploading"
    :z-index="1160"
    :brands="[{ label: brandName, value: brandId }]"
    :categories="categories.data.value?.items ?? []"
    :initial-brand="brandId"
    :image-only="role === 'product_image' || role === 'symbol'"
    @saved="
      pickerVersion++;
      openPicker();
    "
  />
</template>
