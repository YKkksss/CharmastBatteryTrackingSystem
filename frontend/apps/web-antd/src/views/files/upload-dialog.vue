<script lang="ts" setup>
import type { UploadProps } from 'ant-design-vue';

import type { FileCategory } from '#/api/core/files';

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

import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import {
  acceptedFiles,
  clearReuseOptions,
  createUploadItem,
  runUploadQueue,
} from './upload-queue';
import FileModelSelect from './file-model-select.vue';

const props = defineProps<{
  brands: { label: string; value: string }[];
  categories: FileCategory[];
  initialBrand?: string;
  imageOnly?: boolean;
  targetFile?: { category_id: string; id: string; owner_brand_id: string };
}>();
const emit = defineEmits<{ saved: [] }>();
const opened = defineModel<boolean>('open', { required: true });
const items = ref<UploadItem[]>([]);
const rejected = ref<string[]>([]);
const controller = shallowRef<AbortController>();
const defaults = reactive<{ brand?: string; category?: string }>({});
const running = computed(() => Boolean(controller.value));
const accepted = computed(() =>
  props.imageOnly
    ? acceptedFiles
        .split(',')
        .filter((value) => value !== '.pdf')
        .join(',')
    : acceptedFiles,
);
const categories = computed(() =>
  props.categories.map((category) => ({
    label: category.display_name,
    value: category.id,
  })),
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
const missingMetadata = computed(
  () =>
    !props.targetFile &&
    pending.value.some(
      (item) =>
        !(item.brand ?? defaults.brand) ||
        !(item.category ?? defaults.category) ||
        !item.name.trim(),
    ),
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
  defaults.brand = value ? props.initialBrand : undefined;
  defaults.category = undefined;
});
watch(
  () => defaults.brand,
  () => {
    for (const item of pending.value) {
      if (!item.brand) {
        item.modelIds = undefined;
        clearReuseOptions(item);
      }
    }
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

function setBrand(item: UploadItem, brand: string | undefined) {
  const previousBrand = item.brand ?? defaults.brand;
  item.brand = brand;
  if ((brand ?? defaults.brand) !== previousBrand) {
    item.modelIds = undefined;
    clearReuseOptions(item);
  }
}

function removeItem(id: string) {
  items.value = items.value.filter((item) => item.id !== id);
}

function uploadRequest(item: UploadItem): UploadRequest | undefined {
  if (props.targetFile)
    return {
      brand: props.targetFile.owner_brand_id,
      category: props.targetFile.category_id,
      item,
      targetFileId: props.targetFile.id,
    };
  const brand = item.brand ?? defaults.brand;
  const category = item.category ?? defaults.category;
  if (
    !brand ||
    !category ||
    !item.name.trim() ||
    (item.reuseOptions.length && !item.distinct && !item.reuseVersion)
  )
    return;
  return { brand, category, item };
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
      <Form
        v-if="items.length"
        layout="vertical"
        :disabled="running"
        class="grid gap-4"
      >
        <section
          v-if="!targetFile && pending.length > 1"
          class="rounded-lg border border-border px-5 py-4"
        >
          <p class="mb-3 text-sm text-muted-foreground">
            {{ $t('files.defaultsHint') }}
          </p>
          <div class="dialog-form-fields sm:grid-cols-2">
            <FormItem
              :label="$t('files.defaultBrand')"
              html-for="upload-default-brand"
            >
              <Select
                id="upload-default-brand"
                v-model:value="defaults.brand"
                :options="brands"
                option-filter-prop="label"
                allow-clear
                show-search
              />
            </FormItem>
            <FormItem
              :label="$t('files.defaultCategory')"
              html-for="upload-default-category"
            >
              <Select
                id="upload-default-category"
                v-model:value="defaults.category"
                :options="categories"
                option-filter-prop="label"
                allow-clear
                show-search
              />
            </FormItem>
          </div>
        </section>
        <section
          v-for="item in items"
          :key="item.id"
          class="grid min-w-0 gap-4 rounded-lg border border-border px-5 py-4"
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
          <div
            v-if="item.stage !== 'saved'"
            class="dialog-form-fields sm:grid-cols-2"
          >
            <FormItem
              v-if="!targetFile"
              :label="$t('files.brand')"
              :html-for="`upload-brand-${item.id}`"
              required
            >
              <Select
                :id="`upload-brand-${item.id}`"
                :value="item.brand ?? defaults.brand"
                :options="brands"
                option-filter-prop="label"
                allow-clear
                show-search
                @update:value="
                  (brand) =>
                    setBrand(
                      item,
                      typeof brand === 'string' ? brand : undefined,
                    )
                "
              />
            </FormItem>
            <FormItem
              v-if="!targetFile"
              :label="$t('files.category')"
              :html-for="`upload-category-${item.id}`"
              required
            >
              <Select
                :id="`upload-category-${item.id}`"
                :value="item.category ?? defaults.category"
                :options="categories"
                option-filter-prop="label"
                allow-clear
                show-search
                @update:value="
                  (category) =>
                    (item.category =
                      typeof category === 'string' ? category : undefined)
                "
              />
            </FormItem>
            <FormItem
              v-if="!targetFile"
              :label="$t('files.displayName')"
              :html-for="`upload-name-${item.id}`"
              required
            >
              <Input
                :id="`upload-name-${item.id}`"
                v-model:value="item.name"
                :maxlength="160"
              />
            </FormItem>
            <FormItem v-if="!targetFile" :label="$t('files.models')">
              <FileModelSelect
                v-model="item.modelIds"
                :brand="item.brand ?? defaults.brand"
                multiple
              />
            </FormItem>
            <FormItem
              :label="$t('files.versionLabel')"
              :html-for="`upload-version-${item.id}`"
            >
              <Input
                :id="`upload-version-${item.id}`"
                v-model:value="item.version"
                :maxlength="80"
              />
            </FormItem>
          </div>
          <Progress
            v-if="item.stage === 'transferring'"
            :percent="item.progress"
            size="small"
          />
          <div
            v-if="item.session?.sha256"
            class="grid gap-2 text-xs text-muted-foreground"
          >
            <p class="break-all font-mono">SHA-256 {{ item.session.sha256 }}</p>
            <p v-if="item.reused">{{ $t('files.savedWithReuse') }}</p>
          </div>
          <Alert
            v-if="item.error"
            :message="item.error"
            show-icon
            type="warning"
          />
          <div v-if="!targetFile && item.stage !== 'saved'" class="grid gap-2">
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
      <Alert
        v-if="missingMetadata"
        :message="$t('files.missingMetadata')"
        show-icon
        type="info"
      />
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
