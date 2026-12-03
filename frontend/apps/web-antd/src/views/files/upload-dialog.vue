<script lang="ts" setup>
import type { UploadProps } from 'ant-design-vue';

import type { FileCategory, UploadSession } from '#/api/core/files';

import {
  computed,
  onBeforeUnmount,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue';

import { Inbox } from '@vben/icons';

import {
  Alert,
  Button,
  Checkbox,
  Form,
  FormItem,
  Input,
  message,
  Modal,
  Progress,
  Select,
  UploadDragger,
} from 'ant-design-vue';

import { libraryApi } from '#/api/core/files';
import { getApiErrorCode, getApiMessage } from '#/api/request';
import { $t } from '#/locales';

const props = defineProps<{
  categories: FileCategory[];
  brands: { label: string; value: string }[];
  initialBrand?: string;
}>();
const emit = defineEmits<{ saved: [id: string] }>();
const opened = defineModel<boolean>('open', { required: true });
const file = shallowRef<File>();
const upload = shallowRef<UploadSession>();
const running = ref(false);
const progress = ref(0);
const statusMessage = ref('');
const error = ref('');
const reuseOptions = ref<{ label: string; value: string }[]>([]);
const reuseVersion = ref<string>();
const meta = reactive({
  brand: undefined as string | undefined,
  category: undefined as string | undefined,
  name: '',
  version: '',
  distinct: false,
});
const canPrepare = computed(() => file.value && !running.value);
const canSave = computed(
  () =>
    meta.brand &&
    meta.category &&
    meta.name.trim() &&
    !running.value &&
    (reuseOptions.value.length === 0 || meta.distinct || reuseVersion.value),
);
const ready = computed(() => upload.value?.status === 'ready');
const typesByExtension: Record<string, string> = {
  pdf: 'application/pdf',
  png: 'image/png',
  jpeg: 'image/jpeg',
  jpg: 'image/jpeg',
  webp: 'image/webp',
  gif: 'image/gif',
};
let controller: AbortController | undefined;
let uploadKey = '';
let verificationKey = '';
let previousSave: { key: string; serialized: string } | undefined;

watch(opened, (value) => {
  if (!value) {
    controller?.abort();
    return;
  }
  file.value = undefined;
  resetUpload();
  Object.assign(meta, {
    brand: props.initialBrand,
    category: undefined,
    name: '',
    version: '',
    distinct: false,
  });
});
onBeforeUnmount(() => controller?.abort());
watch(() => meta.brand, clearReuseChoice);

function clearReuseChoice() {
  reuseOptions.value = [];
  reuseVersion.value = undefined;
}

function resetUpload() {
  upload.value = undefined;
  progress.value = 0;
  statusMessage.value = '';
  error.value = '';
  clearReuseChoice();
  previousSave = undefined;
  uploadKey = crypto.randomUUID();
  verificationKey = crypto.randomUUID();
}

function mediaType(source: File) {
  return Object.values(typesByExtension).includes(source.type)
    ? source.type
    : (typesByExtension[source.name.split('.').at(-1)?.toLowerCase() ?? ''] ??
        '');
}

const selectFile: UploadProps['beforeUpload'] = (source) => {
  if (!mediaType(source) || source.size === 0) {
    error.value = $t('files.unsupported');
    return false;
  }
  file.value = source;
  resetUpload();
  meta.name =
    source.name.replace(/\.[^.]+$/, '').slice(0, 160) ||
    source.name.slice(0, 160);
  return false;
};

async function prepare(signal: AbortSignal) {
  const source = file.value;
  if (!source) return;
  if (upload.value)
    upload.value = await libraryApi.getUpload(upload.value.id, signal);
  if (upload.value?.status === 'expired' || upload.value?.status === 'failed')
    resetUpload();
  upload.value ??= await libraryApi.start(
    source,
    mediaType(source),
    uploadKey,
    signal,
  );
  const id = upload.value.id;
  if (upload.value.status === 'pending') {
    statusMessage.value = $t('files.transferring');
    await libraryApi.transfer(
      upload.value,
      source,
      (sent) => {
        progress.value = Math.min(100, Math.round((sent * 100) / source.size));
      },
      signal,
    );
    upload.value = await libraryApi.getUpload(id, signal);
  }
  if (upload.value.status === 'uploaded')
    await libraryApi.verify(id, verificationKey, signal);
  progress.value = 100;
  statusMessage.value = $t('files.verifying');
  for (let round = 0; round < 36 && !signal.aborted; round += 1) {
    upload.value = await libraryApi.getUpload(id, signal);
    if (upload.value.status === 'ready') {
      statusMessage.value = $t('files.verified');
      return;
    }
    if (upload.value.status === 'expired' || upload.value.status === 'failed') {
      statusMessage.value = '';
      error.value = upload.value.error?.message ?? $t('files.uploadExpired');
      return;
    }
    await new Promise<void>((resolve) => window.setTimeout(resolve, 1000));
  }
  if (!signal.aborted) statusMessage.value = $t('files.continueVerify');
}

async function save(signal: AbortSignal) {
  if (!upload.value || !meta.brand || !meta.category) return;
  const payload = {
    category_id: meta.category,
    display_name: meta.name.trim(),
    duplicate_action: meta.distinct
      ? ('create_distinct' as const)
      : ('return_existing' as const),
    owner_brand_id: meta.brand,
    reuse_file_version_id: meta.distinct ? undefined : reuseVersion.value,
    upload_id: upload.value.id,
    version_label: meta.version.trim() || undefined,
  };
  const serialized = JSON.stringify(payload);
  if (previousSave?.serialized !== serialized)
    previousSave = { key: crypto.randomUUID(), serialized };
  const result = await libraryApi.create(payload, previousSave.key, signal);
  if (signal.aborted) return;
  message.success(
    $t(result.reused_blob ? 'files.savedWithReuse' : 'files.saved'),
  );
  opened.value = false;
  emit('saved', result.file.id);
}

async function submit() {
  if (running.value || (ready.value ? !canSave.value : !canPrepare.value))
    return;
  const ticket = new AbortController();
  controller = ticket;
  running.value = true;
  error.value = '';
  try {
    if (ready.value) await save(ticket.signal);
    else await prepare(ticket.signal);
  } catch (failure) {
    if (ticket.signal.aborted) return;
    if (getApiErrorCode(failure) === 'FILE_DUPLICATE_AMBIGUOUS') {
      const response = (
        failure as {
          response: {
            data: {
              details: {
                candidates: {
                  display_name: string;
                  file_version_id: string;
                  original_filename: string;
                  version_no: number;
                }[];
              };
            };
          };
        }
      ).response;
      reuseOptions.value = (response.data.details.candidates ?? []).map(
        (item) => ({
          label: `${item.display_name} · ${item.original_filename} · V${item.version_no} · ${item.file_version_id.slice(-8)}`,
          value: item.file_version_id,
        }),
      );
    }
    error.value = getApiMessage(failure, $t('files.uploadFailed'));
  } finally {
    if (controller === ticket) {
      controller = undefined;
      running.value = false;
    }
  }
}
</script>

<template>
  <Modal
    v-model:open="opened"
    :title="$t('files.upload')"
    width="min(680px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '68dvh', overflowY: 'auto' }"
    :mask-closable="!running"
    centered
  >
    <div class="grid gap-4">
      <section class="rounded-lg border border-border p-4">
        <Form layout="vertical" :disabled="running">
          <div class="grid grid-cols-2 gap-x-4">
            <FormItem :label="$t('files.brand')" required>
              <Select
                v-model:value="meta.brand"
                :aria-label="$t('files.brand')"
                :options="brands"
                option-filter-prop="label"
                show-search
              />
            </FormItem>
            <FormItem :label="$t('files.category')" required>
              <Select
                v-model:value="meta.category"
                :aria-label="$t('files.category')"
                :options="
                  categories.map((item) => ({
                    label: item.display_name,
                    value: item.id,
                  }))
                "
                option-filter-prop="label"
                show-search
              />
            </FormItem>
            <FormItem
              :label="$t('files.displayName')"
              html-for="library-upload-name"
              required
            >
              <Input
                id="library-upload-name"
                v-model:value="meta.name"
                :maxlength="160"
              />
            </FormItem>
            <FormItem
              :label="$t('files.versionLabel')"
              html-for="library-upload-version"
            >
              <Input
                id="library-upload-version"
                v-model:value="meta.version"
                :maxlength="80"
              />
            </FormItem>
          </div>
          <UploadDragger
            accept=".pdf,.png,.jpg,.jpeg,.webp,.gif"
            class="focus-within:ring-2 focus-within:ring-ring"
            :before-upload="selectFile"
            :disabled="running"
            :height="144"
            :multiple="false"
            :show-upload-list="false"
            @dragover.prevent
            @drop.prevent
            @reject="error = $t('files.unsupported')"
          >
            <p class="ant-upload-drag-icon">
              <Inbox aria-hidden="true" class="mx-auto size-8 text-primary" />
            </p>
            <p class="ant-upload-text">{{ $t('files.dropFile') }}</p>
            <p class="ant-upload-hint">{{ $t('files.dropFileHint') }}</p>
          </UploadDragger>
          <p v-if="file" class="mt-3 break-all text-sm" role="status">
            {{ $t('files.selectedFile', { name: file.name }) }}
          </p>
        </Form>
      </section>
      <section
        v-if="statusMessage || upload?.sha256"
        aria-live="polite"
        class="rounded-lg border border-border p-4"
      >
        <p>{{ statusMessage }}</p>
        <p
          v-if="upload?.media_type && upload.byte_size"
          class="mt-1 text-xs text-muted-foreground"
        >
          {{ upload.media_type }} · {{ upload.byte_size.toLocaleString() }} B
        </p>
        <Progress v-if="progress < 100" :percent="progress" size="small" />
        <div v-if="upload?.sha256" class="mt-2 break-all font-mono text-xs">
          SHA-256 {{ upload.sha256 }}
        </div>
        <div v-if="ready" class="mt-3">
          <Checkbox v-model:checked="meta.distinct" :disabled="running">{{
            $t('files.createDistinct')
          }}</Checkbox>
          <Select
            v-if="reuseOptions.length && !meta.distinct"
            v-model:value="reuseVersion"
            :aria-label="$t('files.reuseChoice')"
            :placeholder="$t('files.reuseChoice')"
            :options="reuseOptions"
            class="mt-2 w-full"
          />
        </div>
      </section>
      <Alert
        v-if="error"
        :message="error"
        :type="reuseOptions.length ? 'warning' : 'error'"
        show-icon
      />
    </div>
    <template #footer>
      <div class="flex justify-end gap-2">
        <Button @click="opened = false">{{ $t('catalog.cancel') }}</Button>
        <Button
          type="primary"
          :loading="running"
          :disabled="ready ? !canSave : !canPrepare"
          @click="submit"
        >
          {{ $t(ready ? 'files.save' : 'files.check') }}
        </Button>
      </div>
    </template>
  </Modal>
</template>
