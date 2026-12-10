<script lang="ts" setup>
import {
  ArrowDown,
  ArrowRightLeft,
  ArrowUp,
  Eye,
  RotateCw,
  Save,
  SquarePen,
  Trash2,
  X,
} from '@vben/icons';

import type { TableColumnsType } from 'ant-design-vue';

import type {
  AuthorizedFileVersion,
  BatchAttachment,
  BatchAttachmentDraft,
  BatchAttachmentInput,
  LibraryFile,
} from '#/api/core/files';

import { computed, h, onBeforeUnmount, ref, watch } from 'vue';

import {
  Alert,
  Button,
  Card,
  Checkbox,
  Form,
  FormItem,
  Input,
  message,
  Modal,
  Skeleton,
  Table,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { attachmentContentUrl, libraryApi } from '#/api/core/files';
import { getApiErrorCode, getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import AttachmentLibraryPicker from './attachment-library-picker.vue';
import ExternalAttachmentDialog from './external-attachment-dialog.vue';
import { useCatalogLoad } from './catalog-state';

const props = defineProps<{
  batchId: string;
  brandId: string;
  editable: boolean;
  version: number;
}>();
const emit = defineEmits<{ saved: [] }>();
const { allowsPage } = useStaffPermissions();
const canUseLibrary = computed(() => allowsPage('page.files'));
const result = useCatalogLoad(
  computed(() => [props.brandId, props.batchId] as const),
  ([brand, batch], signal) => libraryApi.batchAttachments(brand, batch, signal),
);
const { data, error, loading, reload } = result;
const opened = ref(false);
const tab = ref('draft');
const working = ref(false);
const conflict = ref(false);
const editError = ref('');
const selectionNotice = ref('');
const selectedSlot = ref<string>();
const addingExternal = ref(false);
const items = ref<BatchAttachment[]>([]);
const editorVersion = ref(0);
const baseline = ref('');
const changed = computed(
  () => JSON.stringify(items.value.map(fields)) !== baseline.value,
);
const dismiss = useDialogDismiss({
  isDirty: () => changed.value,
  isBusy: () => working.value,
  close: () => {
    opened.value = false;
    items.value = [];
    baseline.value = '';
  },
});
let controller: AbortController | undefined;

const { rowSelection } = usePageRowSelection(() => data.value?.attachments);
const columns = computed<TableColumnsType<BatchAttachment>>(() => [
  { title: $t('files.name'), key: 'name' },
  { title: $t('files.category'), dataIndex: 'category_name', width: 160 },
  { title: $t('files.version'), key: 'version', width: 120 },
  { title: $t('attachments.visibility'), key: 'visibility', width: 125 },
  { title: $t('files.actions'), key: 'actions', width: 85 },
]);

function fields(item: BatchAttachment): BatchAttachmentInput {
  return {
    slot_key: item.slot_key,
    file_version_id: item.file_version_id,
    grant_id: item.grant_id,
    external_url: item.external_url,
    role: item.role,
    display_name: item.display_name.trim(),
    description: item.description.trim(),
    visible: item.visible,
  };
}

function addExternal(item: BatchAttachment) {
  if (items.value.length >= 100) return;
  items.value.push(item);
  tab.value = 'draft';
}

const canSave = computed(
  () =>
    props.editable &&
    !working.value &&
    !conflict.value &&
    items.value.every((item) => item.available && item.display_name.trim()) &&
    changed.value,
);
watch(
  () => props.version,
  (version) => {
    if (data.value?.version !== version) reload();
  },
);
onBeforeUnmount(() => controller?.abort());

function loadEditor(draft: BatchAttachmentDraft) {
  items.value = draft.attachments.map((item) => ({ ...item }));
  editorVersion.value = draft.version;
  baseline.value = JSON.stringify(items.value.map(fields));
  conflict.value = false;
  editError.value = '';
  selectionNotice.value = '';
  selectedSlot.value = undefined;
  tab.value = items.value.length || !canUseLibrary.value ? 'draft' : 'library';
}

function open() {
  if (!data.value || !props.editable) return;
  loadEditor(data.value);
  opened.value = true;
}

function select(file: LibraryFile, version: AuthorizedFileVersion) {
  const index = items.value.findIndex(
    (item) => item.slot_key === selectedSlot.value,
  );
  const previous = items.value[index];
  if (!previous && items.value.length >= 100) return;
  const entry: BatchAttachment = {
    available: true,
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
  if (previous) {
    items.value[index] = entry;
    selectedSlot.value = undefined;
    tab.value = 'draft';
  } else {
    items.value.push(entry);
    selectionNotice.value = $t('attachments.selected', {
      name: file.display_name,
    });
  }
}

function replace(item: BatchAttachment) {
  selectedSlot.value = item.slot_key;
  selectionNotice.value = '';
  tab.value = 'library';
}

function move(index: number, offset: number) {
  const item = items.value[index];
  const neighbor = items.value[index + offset];
  if (item && neighbor) {
    items.value[index] = neighbor;
    items.value[index + offset] = item;
  }
}

async function loadLatest() {
  if (working.value) return;
  const ticket = new AbortController();
  controller = ticket;
  working.value = true;
  try {
    const draft = await libraryApi.batchAttachments(
      props.brandId,
      props.batchId,
      ticket.signal,
    );
    if (ticket.signal.aborted) return;
    data.value = draft;
    loadEditor(draft);
  } catch (reason) {
    if (!ticket.signal.aborted)
      editError.value = getApiMessage(reason, $t('catalog.loadFailed'));
  } finally {
    if (controller === ticket) {
      controller = undefined;
      working.value = false;
    }
  }
}

async function save() {
  if (!canSave.value) {
    editError.value = $t('catalog.saveFailed');
    return;
  }
  const ticket = new AbortController();
  controller = ticket;
  working.value = true;
  editError.value = '';
  try {
    const saved = await libraryApi.saveBatchAttachments(
      props.brandId,
      props.batchId,
      items.value.map(fields),
      editorVersion.value,
      ticket.signal,
    );
    if (ticket.signal.aborted) return;
    data.value = saved;
    opened.value = false;
    emit('saved');
    message.success($t('attachments.saved'));
  } catch (reason) {
    if (ticket.signal.aborted) return;
    conflict.value = getHttpStatus(reason) === 412;
    if (getApiErrorCode(reason) === 'FILE_GRANT_REQUIRED') {
      const failure = reason as {
        response?: { data?: { details?: { slot_key?: string } } };
      };
      const slot = failure.response?.data?.details?.slot_key;
      const unavailable = items.value.find((item) => item.slot_key === slot);
      if (unavailable) unavailable.available = false;
    }
    editError.value = getApiMessage(reason, $t('attachments.saveFailed'));
  } finally {
    if (controller === ticket) {
      controller = undefined;
      working.value = false;
    }
  }
}
</script>

<template>
  <Card :title="$t('attachments.title')" size="small">
    <template v-if="editable" #extra>
      <Button size="small" :disabled="!data || loading" @click="open"
        ><template #icon
          ><SquarePen aria-hidden="true" class="size-4" /></template
        >{{ $t('attachments.edit') }}</Button
      >
    </template>
    <Alert v-if="error" :message="error" show-icon type="error">
      <template #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Skeleton v-else-if="!data && loading" active />
    <Table
      v-else-if="data"
      :columns="columns"
      :row-selection="rowSelection"
      :data-source="data.attachments"
      :pagination="false"
      :locale="{ emptyText: $t('attachments.empty') }"
      :scroll="{ x: 660 }"
      row-key="slot_key"
      size="small"
    >
      <template #bodyCell="{ column, record }">
        <div v-if="column.key === 'name'" class="min-w-0 break-all">
          <p class="font-medium">{{ record.display_name }}</p>
          <p
            v-if="record.description"
            class="whitespace-pre-wrap text-xs text-muted-foreground"
          >
            {{ record.description }}
          </p>
        </div>
        <template v-else-if="column.key === 'version'">{{
          record.external_url
            ? $t('files.sourceExternal')
            : record.version_label || 'V' + record.version_no
        }}</template>
        <template v-else-if="column.key === 'visibility'">
          <Tag v-if="!record.available" color="red">{{
            $t('attachments.unavailable')
          }}</Tag>
          <Tag v-else :color="record.visible ? 'blue' : undefined">{{
            $t(record.visible ? 'attachments.visible' : 'attachments.hidden')
          }}</Tag>
        </template>
        <a
          v-else-if="
            column.key === 'actions' &&
            record.available &&
            (canUseLibrary || record.external_url)
          "
          :href="attachmentContentUrl(record as BatchAttachment)"
          target="_blank"
          rel="noopener noreferrer"
          class="inline-flex items-center gap-1.5 text-primary hover:underline"
          ><Eye aria-hidden="true" class="size-4" />{{ $t('files.preview') }}</a
        >
      </template>
    </Table>
  </Card>
  <Modal
    :open="opened"
    :title="$t('attachments.edit')"
    width="min(1040px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '68dvh', overflowY: 'auto' }"
    :cancel-text="$t('catalog.cancel')"
    :cancel-button-props="{
      disabled: working,
      icon: h(X, { class: 'size-4' }),
    }"
    :closable="!working"
    :keyboard="!working"
    :mask-closable="!working"
    :confirm-loading="working"
    :ok-button-props="{
      disabled: !canSave,
      icon: h(Save, { class: 'size-4' }),
    }"
    :ok-text="$t('catalog.saveDraft')"
    centered
    destroy-on-close
    @cancel="dismiss"
    @ok="save"
  >
    <div class="grid gap-4">
      <p class="text-sm text-muted-foreground">{{ $t('attachments.help') }}</p>
      <Alert
        v-if="editError"
        :message="editError"
        show-icon
        :type="conflict ? 'warning' : 'error'"
      >
        <template v-if="conflict" #action>
          <Button size="small" :disabled="working" @click="loadLatest"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('attachments.reloadDiscard') }}</Button
          >
        </template>
      </Alert>
      <Tabs
        v-model:active-key="tab"
        size="small"
        @change="
          (next) => {
            if (next === 'draft') selectedSlot = undefined;
          }
        "
      >
        <TabPane
          key="draft"
          :tab="$t('attachments.draftItems', { count: items.length })"
        >
          <Button
            size="small"
            :disabled="working || items.length >= 100"
            class="mb-3"
            @click="addingExternal = true"
          >
            {{ $t('files.externalLink') }}
          </Button>
          <Form layout="vertical" class="grid gap-4" :disabled="working">
            <p v-if="!items.length" class="text-sm text-muted-foreground">
              {{ $t('attachments.empty') }}
            </p>
            <section
              v-for="(item, index) in items"
              :key="item.slot_key"
              class="grid gap-4 rounded-lg border border-border px-5 py-4"
            >
              <div class="flex flex-wrap items-start justify-between gap-3">
                <div class="min-w-0 break-all">
                  <h3 class="font-medium">
                    {{ item.external_url || item.original_filename }}
                  </h3>
                  <span class="text-xs text-muted-foreground"
                    >{{
                      item.external_url
                        ? $t('files.sourceExternal')
                        : item.version_label || 'V' + item.version_no
                    }}
                    · {{ item.category_name }}</span
                  >
                </div>
                <div class="flex flex-wrap items-center gap-1">
                  <Button
                    size="small"
                    type="text"
                    :disabled="working || index === 0"
                    @click="move(index, -1)"
                    ><template #icon
                      ><ArrowUp aria-hidden="true" class="size-4" /></template
                    >{{ $t('attachments.moveUp') }}</Button
                  >
                  <Button
                    size="small"
                    type="text"
                    :disabled="working || index === items.length - 1"
                    @click="move(index, 1)"
                    ><template #icon
                      ><ArrowDown aria-hidden="true" class="size-4" /></template
                    >{{ $t('attachments.moveDown') }}</Button
                  >
                  <Button
                    size="small"
                    type="text"
                    :disabled="working"
                    v-if="canUseLibrary"
                    @click="replace(item)"
                    ><template #icon
                      ><ArrowRightLeft
                        aria-hidden="true"
                        class="size-4" /></template
                    >{{ $t('attachments.replace') }}</Button
                  >
                  <Button
                    size="small"
                    type="text"
                    danger
                    :disabled="working"
                    @click="items.splice(index, 1)"
                    ><template #icon
                      ><Trash2 aria-hidden="true" class="size-4" /></template
                    >{{ $t('files.remove') }}</Button
                  >
                </div>
              </div>
              <Alert
                v-if="!item.available"
                :message="$t('attachments.unavailableHelp')"
                show-icon
                type="warning"
              />
              <div class="dialog-form-fields sm:grid-cols-2">
                <FormItem
                  :label="$t('files.displayName')"
                  :html-for="`attachment-name-${item.slot_key}`"
                  required
                >
                  <Input
                    :id="`attachment-name-${item.slot_key}`"
                    v-model:value="item.display_name"
                    :maxlength="160"
                  />
                </FormItem>
                <FormItem
                  :label="$t('attachments.description')"
                  :html-for="`attachment-description-${item.slot_key}`"
                >
                  <Input.TextArea
                    :id="`attachment-description-${item.slot_key}`"
                    v-model:value="item.description"
                    :auto-size="{ minRows: 1, maxRows: 4 }"
                    :maxlength="500"
                  />
                </FormItem>
              </div>
              <Checkbox v-model:checked="item.visible">{{
                $t('attachments.showInPage')
              }}</Checkbox>
            </section>
          </Form>
        </TabPane>
        <TabPane
          v-if="canUseLibrary"
          key="library"
          :tab="$t('attachments.library')"
        >
          <div class="grid gap-3">
            <Alert
              v-if="selectedSlot"
              :message="$t('attachments.chooseReplacement')"
              show-icon
              type="info"
            />
            <Alert
              v-else-if="items.length >= 100"
              :message="$t('attachments.limit')"
              show-icon
              type="warning"
            />
            <p
              v-else-if="selectionNotice"
              class="text-sm text-primary"
              role="status"
            >
              {{ selectionNotice }}
            </p>
            <AttachmentLibraryPicker
              v-if="opened"
              :brand-id="brandId"
              :disabled="working || (!selectedSlot && items.length >= 100)"
              @select="select"
            />
          </div>
        </TabPane>
      </Tabs>
    </div>
  </Modal>
  <ExternalAttachmentDialog v-model:open="addingExternal" @add="addExternal" />
</template>
