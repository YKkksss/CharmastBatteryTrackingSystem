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
  Link2,
  Plus,
  Trash2,
  Upload,
} from '@vben/icons';
import {
  Alert,
  Button,
  Card,
  Form,
  FormItem,
  Input,
  Modal,
  Space,
  Tag,
} from 'ant-design-vue';

import { attachmentContentUrl } from '#/api/core/files';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import UploadDialog from '#/views/files/upload-dialog.vue';

import AttachmentLibraryPicker from './attachment-library-picker.vue';
import ContentVisibility from './content-visibility.vue';
import ExternalAttachmentDialog from './external-attachment-dialog.vue';
import {
  attachmentFromLibrary,
  belongsToContentRole,
} from './content-attachment-role';

const props = defineProps<{
  brandId: string;
  contentOnly?: boolean;
  disabled: boolean;
  excludedSlots?: ReadonlySet<string>;
  libraryOnly?: boolean;
  role: ContentAttachmentRole;
}>();
const attachments = defineModel<BatchAttachment[]>({ required: true });
const hidden = defineModel<string[]>('hidden');
const { allows, allowsPage } = useStaffPermissions();
const canUseLibrary = computed(() => allowsPage('page.files'));
const choosing = ref(false);
const selectingSource = ref(false);
const uploading = ref(false);
const addingExternal = ref(false);
const pickerVersion = ref(0);
const error = ref('');
const replacing = ref<string>();
const singleDeclaration = computed(
  () => (props.contentOnly || props.libraryOnly) && props.role === 'declaration',
);
const items = computed(() =>
  attachments.value.filter(
    (item) =>
      !props.excludedSlots?.has(item.slot_key) &&
      belongsToContentRole(item, props.role),
  ),
);

const compact = computed(
  () => props.contentOnly && ['report', 'declaration'].includes(props.role),
);
const sources = computed(() =>
  [
    {
      enabled: !props.libraryOnly && allows('file.upload'),
      label: 'content-editor.upload',
      icon: Upload,
      open: () => (uploading.value = true),
    },
    {
      enabled: canUseLibrary.value,
      label: 'content-editor.addAttachment',
      icon: FolderOpen,
      open: () => openPicker(),
    },
    {
      enabled: !props.libraryOnly && props.role === 'report',
      label: 'files.externalLink',
      icon: Link2,
      open: () => (addingExternal.value = true),
    },
  ].filter((source) => source.enabled),
);
const canAdd = computed(
  () =>
    !props.disabled &&
    (!singleDeclaration.value || !items.value.length) &&
    sources.value.length > 0,
);

function openSource(open: () => void) {
  selectingSource.value = false;
  if (canAdd.value && attachments.value.length < 100) open();
}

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
  selectMany([{ file, version }]);
}

function selectMany(choices: { file: LibraryFile; version: AuthorizedFileVersion }[]) {
  if (props.disabled || !choices.length) return;
  if ((replacing.value || singleDeclaration.value) && choices.length > 1) return;
  if (choices.some(({ version: { media_type: type } }) =>
    (props.role === 'declaration' && type !== 'application/pdf') ||
    (['product_image', 'symbol'].includes(props.role) && !type.startsWith('image/')),
  )) {
    error.value = $t('content-editor.fileMismatch');
    return;
  }
  const previous = attachments.value.find(
    (item) => item.slot_key === replacing.value,
  );
  if (singleDeclaration.value && !previous && items.value.length > 0) return;
  if (!previous && attachments.value.length + choices.length > 100) {
    error.value = $t('content-editor.fileLimit');
    return;
  }
  const next = [...attachments.value];
  for (const { file, version } of choices) {
    if (props.libraryOnly && next.some((item) =>
      item !== previous && item.role === props.role && item.file_version_id === version.id,
    )) {
      error.value = $t('attachments.alreadyAdded');
      return;
    }
    const item = attachmentFromLibrary(file, version, props.role, previous);
    if (previous) next[next.indexOf(previous)] = item;
    else next.push(item);
  }
  attachments.value = next;
  choosing.value = false;
}

function edit(item: BatchAttachment, changes: Partial<BatchAttachment>) {
  attachments.value = attachments.value.map((entry) =>
    entry.slot_key === item.slot_key ? { ...entry, ...changes } : entry,
  );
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
    :title="
      singleDeclaration
        ? $t('content-editor.singleDeclaration')
        : $t(`content-editor.${role}`)
    "
    class="dialog-form-section"
  >
    <template #extra>
      <Button
        v-if="canAdd && compact"
        size="small"
        :disabled="attachments.length >= 100"
        @click="selectingSource = true"
      >
        <template #icon><Plus aria-hidden="true" class="size-4" /></template>
        {{ $t('content-editor.add') }}
      </Button>
      <Space v-else-if="canAdd" wrap>
        <Button
          v-for="source in sources"
          :key="source.label"
          size="small"
          :disabled="
            source.label === 'files.externalLink' && attachments.length >= 100
          "
          @click="source.open()"
        >
          <template #icon>
            <component :is="source.icon" aria-hidden="true" class="size-4" />
          </template>
          {{ $t(source.label) }}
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
              v-if="!contentOnly"
              size="small"
              :aria-label="$t('content-editor.moveUp')"
              :title="$t('content-editor.moveUp')"
              :disabled="index === 0"
              @click="move(item, items[index - 1])"
              ><template #icon
                ><ArrowUp aria-hidden="true" class="size-4" /></template
            ></Button>
            <Button
              v-if="!contentOnly"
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
          <FormItem :label="$t('files.name')" :data-content-field="item.slot_key" required>
            <Input :value="item.display_name" :maxlength="160" @update:value="edit(item, { display_name: $event })" />
          </FormItem>
          <FormItem :label="$t('attachments.description')">
            <Input :value="item.description" :maxlength="500" @update:value="edit(item, { description: $event })" />
          </FormItem>
          <ContentVisibility
            :checked="item.visible"
            @update:checked="edit(item, { visible: $event })"
            v-model:hidden="hidden"
            :item-key="item.slot_key"
            :label="
              item.display_name || item.original_filename || $t('files.name')
            "
          />
        </Form>
      </div>
    </div>
  </Card>
  <Modal
    v-if="compact && canAdd"
    v-model:open="selectingSource"
    centered
    :title="$t('content-editor.chooseAttachmentSource')"
    :footer="null"
    :width="360"
    :z-index="1150"
  >
    <div class="grid gap-3 pt-2">
      <Button
        v-for="source in sources"
        :key="source.label"
        block
        size="large"
        @click="openSource(source.open)"
      >
        <template #icon>
          <component :is="source.icon" aria-hidden="true" class="size-4" />
        </template>
        {{ $t(source.label) }}
      </Button>
    </div>
  </Modal>
  <Modal
    v-if="canUseLibrary"
    v-model:open="choosing"
    :title="$t('content-editor.addAttachment')"
    centered
    width="min(1200px, calc(100vw - 32px))"
    :body-style="{ maxHeight: 'min(78dvh, calc(100dvh - 120px))', overflowY: 'auto' }"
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
      :multiple="!replacing && !singleDeclaration"
      @select="select"
      @select-many="selectMany"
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
    :image-only="role === 'product_image' || role === 'symbol'"
    @saved="
      pickerVersion++;
      openPicker();
    "
  />
</template>
