<script lang="ts" setup>
import type { UploadProps } from 'ant-design-vue';

import type { UploadItem, UploadRequest } from './upload-queue';

import {
  computed,
  onBeforeUnmount,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue';

import { Inbox, RotateCw, Square, Trash2, Upload, X } from '@vben/icons';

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
  Tag,
  UploadDragger,
} from 'ant-design-vue';

import { getBrandOptionsApi } from '#/api/core/brands';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useCatalogLoad } from '../catalog/catalog-state';
import FileModelSelect from './file-model-select.vue';
import {
  acceptedFiles,
  clearReuseOptions,
  createUploadItem,
  runUploadQueue,
} from './upload-queue';

const props = defineProps<{
  brands?: { label: string; value: string }[];
  imageOnly?: boolean;
  targetFile?: { id: string };
}>();
const emit = defineEmits<{ saved: [] }>();
const opened = defineModel<boolean>('open', { required: true });
const items = ref<UploadItem[]>([]);
const rejected = ref<string[]>([]);
const controller = shallowRef<AbortController>();
const labels = reactive<{ brand?: string; models: string[] }>({ models: [] });
const running = computed(() => Boolean(controller.value));
const brandQuery = useCatalogLoad(
  computed(
    () => (opened.value && !props.targetFile && !props.brands) || undefined,
  ),
  async (_, signal) => {
    const brands = [];
    for (let page = 1; ; page += 1) {
      const result = await getBrandOptionsApi(page, signal);
      brands.push(...result.items);
      if (!result.items.length || brands.length >= result.total) return brands;
    }
  },
);
const brandOptions = computed(
  () =>
    props.brands ??
    (brandQuery.data.value ?? [])
      .filter((brand) => brand.status === 'active')
      .map((brand) => ({ label: brand.internal_name, value: brand.id })),
);
const accepted = computed(() =>
  props.imageOnly
    ? acceptedFiles
        .split(',')
        .filter((value) => value !== '.pdf')
        .join(',')
    : acceptedFiles,
);
const pending = computed(() =>
  items.value.filter((item) => item.stage !== 'saved'),
);
const requests = computed(() =>
  pending.value.flatMap((item) => {
    const request = uploadRequest(item);
    return request ? [request] : [];
  }),
);
const dismiss = useDialogDismiss({
  isDirty: () => pending.value.length > 0,
  isBusy: () => running.value,
  close: () => {
    opened.value = false;
  },
});
const stages: Record<UploadItem['stage'], string> = {
  ready: 'files.verified',
  saved: 'files.saved',
  saving: 'files.saving',
  transferring: 'files.transferring',
  verifying: 'files.verifying',
  waiting: 'files.waiting',
};

watch(opened, (value) => {
  if (!value) {
    controller.value?.abort();
    controller.value = undefined;
  }
  items.value = [];
  rejected.value = [];
  labels.brand = undefined;
  labels.models = [];
});
watch(
  () => labels.brand,
  () => {
    for (const item of pending.value) clearReuseOptions(item);
  },
);
onBeforeUnmount(() => controller.value?.abort());

function rejectFiles(sources: File[]) {
  rejected.value = [
    ...new Set([...rejected.value, ...sources.map((file) => file.name)]),
  ];
}

const selectFile: UploadProps['beforeUpload'] = (source) => {
  if (running.value) return false;
  const item = createUploadItem(source);
  if (
    props.targetFile &&
    items.value.some((entry) => entry.stage !== 'saved')
  ) {
    rejectFiles([source]);
    return false;
  }
  if (item && (!props.imageOnly || item.mediaType.startsWith('image/')))
    items.value.push(item);
  else rejectFiles([source]);
  return false;
};

function removeItem(id: string) {
  items.value = items.value.filter((item) => item.id !== id);
}

function uploadRequest(item: UploadItem): undefined | UploadRequest {
  if (props.targetFile)
    return {
      item,
      targetFileId: props.targetFile.id,
    };
  if (item.reuseOptions.length && !item.distinct && !item.reuseVersion) return;
  return { brand: labels.brand, item, modelIds: labels.models };
}

async function submit(work: UploadRequest[]) {
  if (controller.value || !work.length) return;
  const ticket = new AbortController();
  controller.value = ticket;
  try {
    const saved = await runUploadQueue(work, ticket.signal);
    if (saved) {
      emit('saved');
      if (controller.value === ticket) {
        message.success($t('files.batchSaved', { count: saved }));
      }
    }
  } finally {
    if (controller.value === ticket) controller.value = undefined;
  }
}

function retry(item: UploadItem) {
  const request = uploadRequest(item);
  if (request) void submit([request]);
}
</script>

<template>
  <Modal
    :open="opened"
    :title="$t(targetFile ? 'files.uploadVersion' : 'files.upload')"
    width="min(860px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '68dvh', overflowY: 'auto' }"
    :closable="!running"
    :keyboard="!running"
    :mask-closable="!running"
    centered
    @cancel="dismiss"
  >
    <div class="grid gap-4">
      <Form
        v-if="opened && !targetFile"
        layout="vertical"
        :disabled="running"
        class="dialog-form-fields sm:grid-cols-2"
      >
        <FormItem :label="$t('files.optionalBrand')" html-for="upload-brand">
          <Select
            id="upload-brand"
            v-model:value="labels.brand"
            :options="brandOptions"
            :loading="brandQuery.loading.value"
            :not-found-content="brandQuery.error.value || undefined"
            option-filter-prop="label"
            allow-clear
            show-search
          />
        </FormItem>
        <FormItem :label="$t('files.optionalModels')">
          <FileModelSelect v-model="labels.models" multiple />
        </FormItem>
      </Form>
      <UploadDragger
        :accept="accepted"
        class="focus-within:ring-2 focus-within:ring-ring"
        :before-upload="selectFile"
        :disabled="running"
        :file-list="[]"
        :height="144"
        :multiple="!targetFile"
        :show-upload-list="false"
        @dragover.prevent
        @drop.prevent
        @reject="rejectFiles"
      >
        <p class="ant-upload-drag-icon">
          <Inbox aria-hidden="true" class="mx-auto size-8 text-primary" />
        </p>
        <p class="ant-upload-text">{{ $t('files.dropFile') }}</p>
        <p class="ant-upload-hint">
          {{
            $t(
              imageOnly
                ? 'files.dropImageHint'
                : targetFile
                  ? 'files.dropVersionHint'
                  : 'files.dropFileHint',
            )
          }}
        </p>
      </UploadDragger>
      <Alert
        v-if="rejected.length"
        :message="$t('files.unsupported')"
        :description="rejected.join(' · ')"
        class="break-all"
        show-icon
        type="warning"
        closable
        @close="rejected = []"
      />
      <section aria-labelledby="upload-file-list-title">
        <h3 id="upload-file-list-title" class="mb-2 text-sm font-medium">
          {{ $t('files.selectedFiles') }}
        </h3>
        <Form
          layout="vertical"
          :disabled="running"
          class="min-h-[100px] max-h-[200px] overflow-y-auto rounded-lg border border-border"
        >
          <p
            v-if="!items.length"
            class="px-4 py-3 text-sm text-muted-foreground"
          >
            {{ $t('files.noSelectedFiles') }}
          </p>
          <section
            v-for="item in items"
            :key="item.id"
            class="grid min-w-0 gap-2 px-4 py-3 [&:not(:last-child)]:border-b [&:not(:last-child)]:border-border"
          >
            <div class="flex items-start justify-between gap-3">
              <h3 class="min-w-0 break-all font-medium">
                {{ item.source.name }}
              </h3>
              <div class="flex shrink-0 items-center gap-1">
                <Tag
                  :color="
                    item.stage === 'saved'
                      ? 'green'
                      : item.error
                        ? 'red'
                        : undefined
                  "
                  role="status"
                >
                  {{
                    item.error
                      ? $t('files.needsAttention')
                      : $t(stages[item.stage])
                  }}
                </Tag>
                <Button
                  v-if="item.error"
                  size="small"
                  :disabled="running || !uploadRequest(item)"
                  @click="retry(item)"
                  ><template #icon
                    ><RotateCw aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('files.retry') }}
                </Button>
                <Button
                  v-if="item.stage !== 'saved'"
                  size="small"
                  type="text"
                  :disabled="running"
                  @click="removeItem(item.id)"
                  ><template #icon
                    ><Trash2 aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('files.remove') }}
                </Button>
              </div>
            </div>
            <FormItem
              v-if="targetFile && item.stage !== 'saved'"
              :label="$t('files.versionLabel')"
              :html-for="`upload-version-${item.id}`"
            >
              <Input
                :id="`upload-version-${item.id}`"
                v-model:value="item.version"
                :maxlength="80"
              />
            </FormItem>
            <Progress
              v-if="item.stage === 'transferring'"
              :percent="item.progress"
              size="small"
            />
            <div
              v-if="item.session?.sha256"
              class="grid gap-2 text-xs text-muted-foreground"
            >
              <p class="break-all font-mono">
                SHA-256 {{ item.session.sha256 }}
              </p>
              <p v-if="item.reused">{{ $t('files.savedWithReuse') }}</p>
            </div>
            <Alert
              v-if="item.error"
              :message="item.error"
              show-icon
              type="warning"
            />
            <div
              v-if="
                !targetFile &&
                item.stage !== 'saved' &&
                item.reuseOptions.length
              "
              class="grid gap-2"
            >
              <Checkbox v-model:checked="item.distinct">{{
                $t('files.createDistinct')
              }}</Checkbox>
              <Select
                v-if="item.reuseOptions.length && !item.distinct"
                v-model:value="item.reuseVersion"
                :aria-label="$t('files.reuseChoice')"
                :placeholder="$t('files.reuseChoice')"
                :options="item.reuseOptions"
              />
            </div>
          </section>
        </Form>
      </section>
    </div>
    <template #footer>
      <div class="flex flex-wrap items-center justify-between gap-3 text-left">
        <p class="text-sm text-muted-foreground">
          {{ $t('files.saveAfterVerify') }}
        </p>
        <div class="flex justify-end gap-2">
          <Button v-if="running" @click="controller?.abort()"
            ><template #icon
              ><Square aria-hidden="true" class="size-4"
            /></template>
            {{ $t('files.stopUpload') }}
          </Button>
          <Button v-else @click="dismiss"
            ><template #icon><X aria-hidden="true" class="size-4" /></template
            >{{ $t('files.close') }}</Button
          >
          <Button
            type="primary"
            :loading="running"
            :disabled="!requests.length"
            @click="submit(requests)"
            ><template #icon
              ><Upload aria-hidden="true" class="size-4"
            /></template>
            {{ $t('files.uploadAndSave', { count: requests.length }) }}
          </Button>
        </div>
      </div>
    </template>
  </Modal>
</template>
