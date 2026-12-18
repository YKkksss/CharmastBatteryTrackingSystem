<script lang="ts" setup>
import type { UploadProps } from 'ant-design-vue';

import type { ImportProblem } from './model-import-batch';

import type {
  ModelImportPreview,
  ModelImportResult,
} from '#/api/core/model-import';

import {
  computed,
  nextTick,
  ref,
  shallowRef,
  useTemplateRef,
  watch,
} from 'vue';

import {
  BookOpenText,
  Check,
  Download,
  Eye,
  Inbox,
  RotateCw,
  Trash2,
  Upload,
  X,
} from '@vben/icons';

import {
  Alert,
  Button,
  Checkbox,
  message,
  Modal,
  Select,
  Spin,
  Tag,
  UploadDragger,
} from 'ant-design-vue';

import {
  modelImportApi,
  modelImportConflicts,
  modelImportRowKey,
} from '#/api/core/model-import';
import { contentApi } from '#/api/core/product-content';
import { requestClient } from '#/api/request';
import { getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import { useCatalogLoad } from './catalog-state';
import {
  collectProblems,
  fileIssue,
  prepareImport,
} from './model-import-batch';
import ModelImportDetails from './model-import-details.vue';
import ModelImportReview from './model-import-review.vue';
import ModelQrPreview from './model-qr-preview.vue';

defineProps<{ brandOptions: { label: string; value: string }[] }>();

const emit = defineEmits<{ imported: [brandId?: string] }>();
const templateName = '型号与扫码页资料导入模板.xlsx';
const templateUrl = `${(requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '')}/models/import-template.xlsx`;
const opened = ref(false);
const files = shallowRef<File[]>([]);
const fallbackBrandId = ref<string>();
const { allows } = useStaffPermissions();
const canGenerateQr = computed(() => allows('model.qr.create'));
const qrChoice = ref(true);
const generateQr = computed({
  get: () => canGenerateQr.value && qrChoice.value,
  set: (checked: boolean) => {
    qrChoice.value = checked;
  },
});
const preview = shallowRef<ModelImportPreview>();
const importedQrs = shallowRef<ModelImportResult['items']>([]);
const qrPreview = useTemplateRef('qrPreview');
const reviewPanel = ref<HTMLElement>();
const conflicts = shallowRef<ImportProblem[]>([]);
const showProblems = ref(false);
const expanded = ref('');
const checking = ref(false);
const saving = ref(false);
const failure = ref('');
const retry = ref(0);
const { idempotencyKey, reset } = useCatalogEditor();
const prepared = computed(
  () =>
    preview.value &&
    prepareImport(preview.value, fallbackBrandId.value, generateQr.value),
);
const localProblems = computed(() => {
  const problems: ImportProblem[] = [];
  const accepted: File[] = [];
  for (const file of files.value) {
    const reason = fileIssue(file, accepted);
    if (reason)
      problems.push({
        filename: file.name,
        reason: $t(`model-import.${reason}`),
      });
    else accepted.push(file);
  }
  return problems;
});
const problems = computed(() => [
  ...localProblems.value,
  ...(prepared.value?.problems ?? []),
  ...conflicts.value,
]);
const { data: layout } = useCatalogLoad(
  computed(() => (opened.value && expanded.value ? true : undefined)),
  (_open, signal) => contentApi.layout(signal),
);

function close() {
  opened.value = false;
  files.value = [];
  fallbackBrandId.value = undefined;
  qrChoice.value = true;
  showProblems.value = false;
  reset();
}
const dismiss = useDialogDismiss({
  close,
  isBusy: () => saving.value,
  isDirty: () => files.value.length > 0,
});

function open() {
  close();
  opened.value = true;
}

const selectFile: UploadProps['beforeUpload'] = (file) => {
  if (!saving.value) files.value = [...files.value, file];
  return false;
};

function removeFile(index: number) {
  files.value = files.value.filter((_, i) => i !== index);
}

watch(
  [files, fallbackBrandId, generateQr, retry],
  ([current, selectedBrandId, withQr], _, onCleanup) => {
    preview.value = undefined;
    conflicts.value = [];
    failure.value = '';
    expanded.value = '';
    checking.value = false;
    showProblems.value = false;
    reset();
    if (!current.length || !opened.value) return;
    if (localProblems.value.length) {
      showProblems.value = true;
      return;
    }

    const request = new AbortController();
    checking.value = true;
    const timer = setTimeout(async () => {
      try {
        const result = await modelImportApi.preview(
          current,
          request.signal,
          withQr,
          selectedBrandId,
        );
        if (request.signal.aborted) return;
        preview.value = result;
        if (problems.value.length) showProblems.value = true;
        else if (!result.items.length)
          failure.value = $t('model-import.noModels');
        else if (!prepared.value?.batch)
          failure.value = $t('model-import.unresolvedBrand');
        else {
          await nextTick();
          if (!request.signal.aborted)
            reviewPanel.value?.scrollIntoView({ block: 'start' });
        }
      } catch (reason) {
        if (!request.signal.aborted)
          failure.value = getApiMessage(reason, $t('model-import.checkFailed'));
      } finally {
        if (!request.signal.aborted) checking.value = false;
      }
    }, 120);
    onCleanup(() => {
      clearTimeout(timer);
      request.abort();
    });
  },
);

async function submit() {
  if (checking.value || saving.value) return;
  if (problems.value.length) {
    showProblems.value = true;
    return;
  }
  const batch = prepared.value?.batch;
  if (!batch) return;
  saving.value = true;
  failure.value = '';
  try {
    const result = await modelImportApi.save(batch, idempotencyKey(batch));
    const reused = result.items.filter((item) => item.reused_model).length;
    message.success(
      $t('model-import.success', {
        created: result.total - reused,
        reused,
        codes: result.created_qrs,
      }),
    );
    const importedBrands = new Set(result.items.map((item) => item.brand_id));
    close();
    importedQrs.value = result.items.filter((item) => item.qr_id);
    emit(
      'imported',
      importedBrands.size === 1 ? result.items[0]?.brand_id : undefined,
    );
  } catch (reason) {
    const issues = modelImportConflicts(reason);
    if (issues?.length) {
      conflicts.value = collectProblems([], issues);
      showProblems.value = true;
    } else {
      failure.value = getApiMessage(reason, $t('model-import.saveFailed'));
    }
  } finally {
    saving.value = false;
  }
}

function previewImportedQr(row: ModelImportResult['items'][number]) {
  if (!row.qr_id || !row.qr_token || !row.qr_url) return;
  qrPreview.value?.open(row.brand_id, row.model_id, {
    id: row.qr_id,
    token: row.qr_token,
    url: row.qr_url,
  });
}

defineExpose({ open });
</script>

<template>
  <Modal
    :open="opened"
    width="min(920px, calc(100vw - 32px))"
    :body-style="{
      maxHeight: 'min(76dvh, calc(100dvh - 144px))',
      overflowY: 'auto',
    }"
    :closable="!saving"
    :keyboard="!saving"
    :mask-closable="!saving"
    centered
    @cancel="dismiss"
  >
    <template #title>
      <span class="block text-lg leading-7 font-semibold">{{
        $t('model-import.title')
      }}</span>
    </template>
    <div class="grid gap-6 py-4 sm:gap-8 sm:py-5">
      <section
        class="grid gap-4 rounded-xl border border-border bg-muted/35 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-6 sm:px-6 sm:py-5"
      >
        <div class="flex min-w-0 items-start gap-3 sm:gap-4">
          <div
            class="grid size-10 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary sm:size-11"
          >
            <BookOpenText aria-hidden="true" class="size-5" />
          </div>
          <div class="min-w-0">
            <h3 class="m-0 text-base leading-6 font-semibold">
              {{ $t('model-import.sample') }}
            </h3>
            <p class="mb-0 mt-1.5 text-sm leading-6 text-muted-foreground">
              {{ $t('model-import.sampleHelp') }}
            </p>
          </div>
        </div>
        <Button
          class="w-full sm:w-auto"
          :href="templateUrl"
          :download="templateName"
        >
          <template #icon>
            <Download aria-hidden="true" class="size-4" />
          </template>
          {{ $t('model-import.download') }}
        </Button>
      </section>
      <section class="grid min-w-0 gap-5 sm:gap-6">
        <div>
          <h3 class="m-0 text-base leading-6 font-semibold">
            {{ $t('model-import.uploadTitle') }}
          </h3>
          <p
            class="mb-0 mt-2 max-w-3xl text-sm leading-6 text-muted-foreground"
          >
            {{ $t('model-import.intro') }}
          </p>
        </div>
        <div
          class="model-import-fields grid gap-4 md:grid-cols-[minmax(0,0.85fr)_minmax(0,1.35fr)] md:gap-5"
        >
          <div
            class="grid min-w-0 content-center gap-2 rounded-xl border border-border p-4 sm:gap-3 sm:p-5"
          >
            <label
              for="model-import-fallback-brand"
              class="text-sm font-medium"
            >
              {{ $t('model-import.defaultBrand') }}
            </label>
            <Select
              id="model-import-fallback-brand"
              v-model:value="fallbackBrandId"
              class="w-full"
              aria-describedby="model-import-fallback-brand-help"
              :disabled="saving"
              :options="brandOptions"
              :placeholder="$t('model-import.selectDefaultBrand')"
              allow-clear
            />
            <p
              id="model-import-fallback-brand-help"
              class="m-0 text-sm leading-6 text-muted-foreground"
            >
              {{ $t('model-import.defaultBrandHelp') }}
            </p>
          </div>
          <UploadDragger
            :before-upload="selectFile"
            :disabled="saving"
            :file-list="[]"
            :show-upload-list="false"
            multiple
          >
            <div
              class="flex min-h-36 flex-col items-center justify-center gap-2.5 p-4 sm:min-h-40 sm:gap-3 sm:p-5"
            >
              <div
                class="grid size-10 place-items-center rounded-lg bg-primary/10 text-primary"
              >
                <Inbox aria-hidden="true" class="size-6" />
              </div>
              <div class="grid gap-1.5 text-center">
                <span class="text-sm leading-6 font-medium">{{
                  $t('model-import.chooseFiles')
                }}</span>
                <span class="text-xs leading-5 text-muted-foreground">{{
                  $t('model-import.limits')
                }}</span>
              </div>
            </div>
          </UploadDragger>
        </div>
        <ul
          v-if="files.length"
          class="m-0 grid max-h-32 list-none gap-1 overflow-y-auto p-0"
        >
          <li
            v-for="(file, index) in files"
            :key="index"
            class="flex min-w-0 items-center justify-between gap-2 rounded-md bg-muted/50 px-3 py-1.5 text-sm"
          >
            <span class="min-w-0 break-all">{{ file.name }}</span>
            <Button
              :aria-label="
                $t('model-import.removeFile', { filename: file.name })
              "
              :disabled="saving"
              size="small"
              type="text"
              @click="removeFile(index)"
            >
              <template #icon>
                <Trash2 aria-hidden="true" class="size-4" />
              </template>
            </Button>
          </li>
        </ul>
        <div
          v-if="checking"
          class="flex items-center gap-2 text-sm"
          role="status"
        >
          <Spin size="small" />{{ $t('model-import.checking') }}
        </div>
        <Alert
          v-else-if="problems.length"
          type="error"
          show-icon
          :message="
            $t('model-import.problemSummary', { count: problems.length })
          "
        >
          <template #action>
            <Button size="small" type="link" @click="showProblems = true">
              <template #icon>
                <Eye aria-hidden="true" class="size-4" />
              </template>
              {{ $t('model-import.seeProblems') }}
            </Button>
          </template>
        </Alert>
        <Alert v-if="failure" type="error" show-icon :message="failure">
          <template v-if="!prepared?.batch" #action>
            <Button size="small" @click="retry++">
              <template #icon>
                <RotateCw aria-hidden="true" class="size-4" />
              </template>
              {{ $t('model-import.recheck') }}
            </Button>
          </template>
        </Alert>
        <div
          v-if="preview?.items.length"
          ref="reviewPanel"
          class="grid min-w-0 gap-3"
        >
          <p class="m-0 text-sm font-medium">
            {{
              $t('model-import.previewSummary', {
                files: files.length,
                models: preview.items.length,
              })
            }}
          </p>
          <div class="grid min-w-0 gap-3">
            <div
              v-for="row in preview.items"
              :key="modelImportRowKey(row)"
              class="min-w-0 overflow-hidden rounded-lg border border-border"
            >
              <div
                class="flex items-start justify-between gap-3 px-4 py-3 hover:bg-primary/5"
              >
                <div class="grid min-w-0 gap-1.5">
                  <div
                    class="flex flex-wrap items-center gap-2 break-all font-medium"
                  >
                    <span>{{ row.brand_model || '—' }}</span>
                    <Tag v-if="row.existing_model_id" color="blue" class="m-0">
                      {{ $t('model-import.reuseModel') }}
                    </Tag>
                    <Tag v-if="row.planned_qr_count" color="green" class="m-0">
                      {{ $t('model-import.plannedQr') }}
                    </Tag>
                    <span
                      v-if="row.factory_model"
                      class="font-normal text-muted-foreground"
                      >{{ $t('catalog.factoryModel') }}
                      {{ row.factory_model }}</span
                    >
                  </div>
                  <div class="break-all text-xs text-muted-foreground">
                    {{ row.filename }} / {{ row.sheet }}
                  </div>
                  <div class="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                    <span v-if="row.brand_name" class="wrap-anywhere">
                      <span class="me-1 text-muted-foreground">{{
                        $t('catalog.brand')
                      }}</span>
                      {{ row.brand_name }}
                      <Tag
                        v-if="row.brand_source === 'fallback'"
                        class="ms-1 me-0"
                      >
                        {{ $t('model-import.defaultBrand') }}
                      </Tag>
                    </span>
                  </div>
                </div>
                <Button
                  v-if="generateQr"
                  class="shrink-0"
                  type="link"
                  size="small"
                  :aria-expanded="expanded === modelImportRowKey(row)"
                  @click="
                    expanded =
                      expanded === modelImportRowKey(row)
                        ? ''
                        : modelImportRowKey(row)
                  "
                >
                  <template #icon>
                    <Eye aria-hidden="true" class="size-4" />
                  </template>
                  {{
                    $t(
                      expanded === modelImportRowKey(row)
                        ? 'model-import.hideContent'
                        : 'model-import.viewContent',
                    )
                  }}
                </Button>
              </div>
              <ModelImportReview :row="row" />
              <div
                v-if="expanded === modelImportRowKey(row)"
                class="grid gap-3 bg-muted/30 p-3"
              >
                <ModelImportDetails :item="row" :layout="layout" />
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
    <template #footer>
      <div
        class="flex flex-wrap items-center justify-between gap-4 border-t border-border pt-4 text-start"
      >
        <div class="min-w-0">
          <Checkbox
            v-model:checked="generateQr"
            :disabled="saving || !canGenerateQr"
            aria-describedby="model-import-generate-qr-help"
          >
            {{ $t('model-import.generateQr') }}
          </Checkbox>
          <p
            id="model-import-generate-qr-help"
            class="mb-0 mt-1 text-xs text-muted-foreground"
          >
            {{
              $t(
                generateQr
                  ? 'model-import.generateQrHelp'
                  : 'model-import.modelOnlyHelp',
              )
            }}
          </p>
        </div>
        <div class="ms-auto flex flex-wrap justify-end gap-3">
          <Button :disabled="saving" @click="dismiss">
            <template #icon>
              <X aria-hidden="true" class="size-4" />
            </template>
            {{ $t('catalog.cancel') }}
          </Button>
          <Button
            type="primary"
            :disabled="!prepared?.batch || problems.length > 0"
            :loading="saving"
            @click="submit"
          >
            <template #icon>
              <Upload aria-hidden="true" class="size-4" />
            </template>
            {{ $t('model-import.confirm') }}
          </Button>
        </div>
      </div>
    </template>
  </Modal>
  <Modal
    :open="importedQrs.length > 0"
    :title="$t('model-import.qrResultTitle')"
    width="min(680px, calc(100vw - 32px))"
    centered
    @cancel="importedQrs = []"
  >
    <ul class="m-0 grid max-h-[50dvh] list-none gap-2 overflow-y-auto p-0">
      <li
        v-for="row in importedQrs"
        :key="row.qr_id ?? modelImportRowKey(row)"
        class="flex items-start justify-between gap-3 rounded-lg border border-border px-4 py-3"
      >
        <div class="grid min-w-0 gap-1 break-all">
          <span class="font-medium">{{ row.brand_model }}</span>
          <span class="text-xs text-muted-foreground"
            >{{ row.filename }} / {{ row.sheet }}</span
          >
          <code class="text-xs">{{ row.qr_url }}</code>
        </div>
        <Button size="small" type="link" @click="previewImportedQr(row)">
          <template #icon><Eye aria-hidden="true" class="size-4" /></template>
          {{ $t('content-editor.preview') }}
        </Button>
      </li>
    </ul>
    <template #footer>
      <Button type="primary" @click="importedQrs = []">
        {{ $t('catalog.closeDetails') }}
      </Button>
    </template>
  </Modal>
  <ModelQrPreview ref="qrPreview" />
  <Modal
    v-model:open="showProblems"
    centered
    :title="$t('model-import.problemTitle')"
    width="min(600px, calc(100vw - 32px))"
  >
    <p class="my-3 text-sm">
      {{
        $t(
          conflicts.length
            ? 'model-import.conflictHelp'
            : 'model-import.problemHelp',
        )
      }}
    </p>
    <ol class="m-0 grid max-h-[50dvh] list-none gap-3 overflow-y-auto p-0">
      <li
        v-for="(problem, index) in problems"
        :key="index"
        class="rounded-lg border border-border px-4 py-3"
      >
        <div class="break-all text-sm font-medium">
          {{ problem.filename
          }}<span v-if="problem.sheet"> / {{ problem.sheet }}</span>
        </div>
        <div class="mt-1 break-words text-sm text-destructive">
          {{ problem.reason }}
        </div>
      </li>
    </ol>
    <template #footer>
      <Button v-if="conflicts.length" @click="retry++">
        <template #icon>
          <RotateCw aria-hidden="true" class="size-4" />
        </template>
        {{ $t('model-import.recheck') }}
      </Button>
      <Button type="primary" @click="showProblems = false">
        <template #icon>
          <Check aria-hidden="true" class="size-4" />
        </template>
        {{ $t('model-import.acknowledge') }}
      </Button>
    </template>
  </Modal>
</template>

<style scoped>
.model-import-fields :deep(.ant-upload-drag) {
  height: 100%;
  border-radius: 0.75rem;
}

.model-import-fields :deep(.ant-upload-btn) {
  height: 100%;
  padding: 0;
}
</style>
