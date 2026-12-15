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

import { activeFileCategories } from '#/api/core/files';
import FileBadge from './file-badge.vue';
import { formatSize } from './file-display';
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
  categories?: { label: string; value: string }[];
  imageOnly?: boolean;
  targetFile?: { id: string };
}>();
const emit = defineEmits<{ saved: [] }>();
const opened = defineModel<boolean>('open', { required: true });
const items = ref<UploadItem[]>([]);
const rejected = ref<string[]>([]);
const controller = shallowRef<AbortController>();
const labels = reactive<{
  brand?: string;
  category?: string;
  models: string[];
}>({ models: [] });
const categoryQuery = useCatalogLoad(
  computed(
    () => (opened.value && !props.targetFile && !props.categories) || undefined,
  ),
  (_, signal) => activeFileCategories(signal),
);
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
  labels.category = undefined;
  labels.models = [];
});
watch(
  () => [labels.brand, labels.category, ...labels.models],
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
  return {
    brand: labels.brand,
    category: labels.category,
    item,
    modelIds: labels.models,
  };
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
    width="min(790px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '68dvh', overflowY: 'auto' }"
    :closable="!running"
    :keyboard="!running"
    :mask-closable="!running"
    centered
    @cancel="dismiss"
  >
    <template #title
      ><span class="flex items-center gap-2 text-lg"
        ><Upload class="size-5 text-primary" />{{
          $t(targetFile ? 'files.uploadVersion' : 'files.upload')
        }}</span
      ></template
    >
    <div class="upload-content grid gap-5 py-4">
      <UploadDragger
        :accept="accepted"
        class="focus-within:ring-2 focus-within:ring-ring"
        :before-upload="selectFile"
        :disabled="running"
        :file-list="[]"
        :height="items.length ? 130 : 176"
        :multiple="!targetFile"
        :show-upload-list="false"
        @dragover.prevent
        @drop.prevent
        @reject="rejectFiles"
      >
        <p class="drop-mark">
          <Inbox aria-hidden="true" class="mx-auto size-6 text-primary" />
        </p>
        <p class="mb-1 text-base font-semibold">{{ $t('files.dropFile') }}</p>
        <p class="text-sm text-muted-foreground">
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
      <Form
        v-if="opened && !targetFile"
        layout="vertical"
        :disabled="running"
        class="upload-labels"
      >
        <FormItem
          :label="$t('files.optionalCategory')"
          html-for="upload-category"
        >
          <Select
            id="upload-category"
            v-model:value="labels.category"
            :options="categories ?? categoryQuery.data.value ?? []"
            :loading="categoryQuery.loading.value"
            :not-found-content="categoryQuery.error.value || undefined"
            :placeholder="$t('files.defaultCategory')"
            option-filter-prop="label"
            allow-clear
            show-search
          />
        </FormItem>
        <FormItem :label="$t('files.optionalBrand')" html-for="upload-brand">
          <Select
            id="upload-brand"
            v-model:value="labels.brand"
            :options="brandOptions"
            :placeholder="$t('files.noBrand')"
            :loading="brandQuery.loading.value"
            :not-found-content="brandQuery.error.value || undefined"
            option-filter-prop="label"
            allow-clear
            show-search
          />
        </FormItem>
        <FormItem :label="$t('files.optionalModels')">
          <FileModelSelect
            v-model="labels.models"
            :disabled="running"
            multiple
          />
        </FormItem>
      </Form>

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
      <section v-if="items.length" aria-labelledby="upload-file-list-title">
        <h3 id="upload-file-list-title" class="mb-2 text-sm font-medium">
          {{ $t('files.queueSummary', { count: items.length }) }} ·
          {{ formatSize(items.reduce((sum, it) => sum + it.source.size, 0)) }}
        </h3>
        <Form
          layout="vertical"
          :disabled="running"
          class="rounded-lg border border-border"
        >
          <section
            v-for="item in items"
            :key="item.id"
            class="grid min-w-0 gap-2 px-4 py-3 [&:not(:last-child)]:border-b [&:not(:last-child)]:border-border"
          >
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div class="flex min-w-0 flex-1 basis-48 items-center gap-3">
                <FileBadge :type="item.mediaType" />
                <div class="min-w-0">
                  <h3 class="break-all font-medium">
                    {{ item.source.name }}
                  </h3>
                  <span class="text-xs text-muted-foreground">{{
                    formatSize(item.source.size)
                  }}</span>
                </div>
              </div>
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
        <div class="flex flex-wrap justify-end gap-2">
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
<style scoped>
.upload-content {
  grid-template-columns: minmax(0, 1fr);
  padding-inline: 1px;
}
.upload-content :deep(.ant-upload-drag) {
  border-color: color-mix(in srgb, hsl(var(--primary)) 45%, hsl(var(--border)));
  background: color-mix(in srgb, hsl(var(--primary)) 4%, hsl(var(--card)));
  border-radius: 8px;
  transition: background 0.2s;
}
.upload-content :deep(.ant-upload-drag .ant-upload-btn) {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}
.upload-content :deep(.ant-upload-drag:hover) {
  background: color-mix(in srgb, hsl(var(--primary)) 8%, hsl(var(--card)));
}
.drop-mark {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  margin: 0 auto 10px !important;
  background: hsl(var(--card));
  border-radius: 8px;
  box-shadow: 0 2px 8px #1554ad18;
}
.upload-labels {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}
.upload-labels :deep(.ant-form-item) {
  margin-bottom: 0;
}
@media (width<720px) {
  .upload-labels {
    grid-template-columns: 1fr;
    gap: 12px;
  }
  .upload-content :deep(.ant-upload-drag) {
    height: auto !important;
    padding-inline: 8px;
  }
}
</style>
