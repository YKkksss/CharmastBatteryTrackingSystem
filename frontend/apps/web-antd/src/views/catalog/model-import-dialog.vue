<script lang="ts" setup>
import type { UploadProps } from 'ant-design-vue';

import type { ModelImportPreview } from '#/api/core/model-import';
import type { ImportProblem } from './model-import-batch';

import { computed, ref, shallowRef, watch } from 'vue';

import {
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
  Modal,
  Select,
  Spin,
  UploadDragger,
  message,
} from 'ant-design-vue';

import {
  modelImportApi,
  modelImportConflicts,
  modelImportRowKey,
} from '#/api/core/model-import';
import { contentApi } from '#/api/core/product-content';
import { getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';
import { useCatalogLoad } from './catalog-state';
import {
  collectProblems,
  fileIssue,
  prepareImport,
} from './model-import-batch';
import ModelImportDetails from './model-import-details.vue';

defineProps<{
  brands: { disabled: boolean; label: string; value: string }[];
}>();
const emit = defineEmits<{ imported: [brandId: string] }>();
const templateName = '欧盟电池法信息导入模板-空白版.xlsx';
const templateUrl = `${import.meta.env.BASE_URL}templates/${templateName}`;
const opened = ref(false);
const brandId = ref<string>();
const templateId = ref<string>();
const files = shallowRef<File[]>([]);
const preview = shallowRef<ModelImportPreview>();
const conflicts = shallowRef<ImportProblem[]>([]);
const showProblems = ref(false);
const expanded = ref('');
const checking = ref(false);
const saving = ref(false);
const failure = ref('');
const retry = ref(0);
const { idempotencyKey, reset } = useCatalogEditor();
const targetBrand = computed(
  () => brandId.value || preview.value?.brand_id || undefined,
);
const prepared = computed(
  () => preview.value && prepareImport(preview.value, brandId.value),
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
  templateId.value = undefined;
  brandId.value = undefined;
  showProblems.value = false;
  reset();
}
const dismiss = useDialogDismiss({
  close,
  isBusy: () => saving.value,
  isDirty: () => files.value.length > 0 || Boolean(templateId.value),
});

function open(initialBrand?: string) {
  close();
  brandId.value = initialBrand;
  opened.value = true;
}
function changeBrand(value: unknown) {
  brandId.value = typeof value === 'string' ? value : undefined;
  templateId.value = undefined;
}
function changeTemplate(value?: string) {
  if (value && !brandId.value) brandId.value = targetBrand.value;
  templateId.value = value;
}

const selectFile: UploadProps['beforeUpload'] = (file) => {
  if (!saving.value) files.value = [...files.value, file];
  return false;
};

function removeFile(index: number) {
  files.value = files.value.filter((_, i) => i !== index);
}

watch(
  [files, brandId, templateId, retry],
  ([current, brand, template], _, onCleanup) => {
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
          brand,
          current,
          request.signal,
          template,
        );
        if (request.signal.aborted) return;
        preview.value = result;
        if (problems.value.length) showProblems.value = true;
        else if (!result.items.length)
          failure.value = $t('model-import.noModels');
        else if (!targetBrand.value)
          failure.value = $t('model-import.chooseBrand');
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
    const result = await modelImportApi.save(
      batch.brand,
      batch.items,
      idempotencyKey(batch),
    );
    const batches = result.items.reduce(
      (sum, item) => sum + item.batch_ids.length,
      0,
    );
    message.success(
      $t('model-import.success', { count: result.total, batches }),
    );
    close();
    emit('imported', batch.brand);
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

defineExpose({ open });
</script>

<template>
  <Modal
    :open="opened"
    :title="$t('model-import.title')"
    width="min(740px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '70dvh', overflowY: 'auto' }"
    :closable="!saving"
    :keyboard="!saving"
    :mask-closable="!saving"
    centered
    @cancel="dismiss"
  >
    <div class="grid gap-5 py-3">
      <section
        class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted/40 p-4"
      >
        <div class="min-w-48 flex-1">
          <h3 class="m-0 text-sm font-semibold">
            {{ $t('model-import.sample') }}
          </h3>
          <p class="mb-0 mt-1 text-sm text-muted-foreground">
            {{ $t('model-import.sampleHelp') }}
          </p>
        </div>
        <Button :href="templateUrl" :download="templateName">
          <template #icon
            ><Download aria-hidden="true" class="size-4"
          /></template>
          {{ $t('model-import.download') }}
        </Button>
      </section>
      <section class="grid min-w-0 gap-4">
        <div>
          <h3 class="m-0 text-sm font-semibold">
            {{ $t('model-import.uploadTitle') }}
          </h3>
          <p class="mb-0 mt-1 text-sm text-muted-foreground">
            {{ $t('model-import.intro') }}
          </p>
        </div>
        <div class="grid gap-4 sm:grid-cols-2">
          <div class="grid min-w-0 gap-2">
            <label for="excel-import-brand">{{
              $t('model-import.targetBrand')
            }}</label>
            <Select
              id="excel-import-brand"
              :aria-label="$t('model-import.targetBrand')"
              :disabled="saving"
              :options="brands"
              :placeholder="$t('model-import.autoBrand')"
              :value="targetBrand"
              allow-clear
              @change="changeBrand"
            />
          </div>
          <div class="grid min-w-0 gap-2">
            <span>{{ $t('catalog.optionalProductTemplate') }}</span>
            <CatalogPicker
              :value="templateId"
              :disabled="!opened || !targetBrand || saving"
              :label="$t('content-editor.chooseTemplate')"
              :load="
                (query, signal) =>
                  contentApi.templateOptions(targetBrand!, query, signal)
              "
              :scope="targetBrand ?? ''"
              @update:value="changeTemplate"
            />
          </div>
        </div>
        <p v-if="templateId" class="m-0 text-sm text-muted-foreground">
          {{ $t('model-import.templateMergeHelp') }}
        </p>
        <UploadDragger
          :before-upload="selectFile"
          :disabled="saving"
          :file-list="[]"
          :show-upload-list="false"
          multiple
        >
          <div class="flex flex-col items-center gap-2 px-4 py-2">
            <Inbox aria-hidden="true" class="size-8 text-primary" />
            <span class="font-medium">{{
              $t('model-import.chooseFiles')
            }}</span>
            <span class="text-xs text-muted-foreground">{{
              $t('model-import.limits')
            }}</span>
          </div>
        </UploadDragger>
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
              <template #icon
                ><Trash2 aria-hidden="true" class="size-4"
              /></template>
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
              <template #icon
                ><Eye aria-hidden="true" class="size-4" /></template
              >{{ $t('model-import.seeProblems') }}
            </Button>
          </template>
        </Alert>
        <Alert v-if="failure" type="error" show-icon :message="failure">
          <template v-if="!prepared?.batch" #action>
            <Button size="small" @click="retry++">
              <template #icon
                ><RotateCw aria-hidden="true" class="size-4" /></template
              >{{ $t('model-import.recheck') }}
            </Button>
          </template>
        </Alert>
        <div v-if="preview?.items.length" class="grid min-w-0 gap-2">
          <p class="m-0 text-sm font-medium">
            {{
              $t('model-import.previewSummary', {
                files: files.length,
                models: preview.items.length,
              })
            }}
          </p>
          <div class="max-h-64 overflow-auto rounded-lg border border-border">
            <div
              v-for="row in preview.items"
              :key="modelImportRowKey(row)"
              class="border-b border-border last:border-b-0"
            >
              <div
                class="flex items-start justify-between gap-3 px-4 py-3 hover:bg-primary/5"
              >
                <div class="grid min-w-0 gap-1.5">
                  <div class="break-all font-medium">
                    {{ row.brand_model || '—'
                    }}<span
                      v-if="row.factory_model"
                      class="ms-3 font-normal text-muted-foreground"
                      >{{ $t('catalog.factoryModel') }}
                      {{ row.factory_model }}</span
                    >
                  </div>
                  <div class="break-all text-xs text-muted-foreground">
                    {{ row.filename }} / {{ row.sheet }}
                  </div>
                  <div class="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                    <span class="wrap-anywhere">
                      <span class="me-1 text-muted-foreground">{{
                        $t('catalog.batchCode')
                      }}</span>
                      {{ row.batch_number || '—' }}
                    </span>
                    <span>
                      <span class="me-1 text-muted-foreground">{{
                        $t('catalog.batchMonth')
                      }}</span>
                      {{ row.manufacture_month || '—' }}
                    </span>
                  </div>
                  <div
                    v-if="row.color_names.length"
                    class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
                  >
                    <span class="wrap-anywhere">
                      <span class="me-1 text-muted-foreground">{{
                        $t('catalog.color')
                      }}</span>
                      {{ row.color_names.join(' / ') }}
                    </span>
                    <span
                      v-if="prepared?.batch && !problems.length"
                      class="text-primary"
                    >
                      {{
                        $t('model-import.plannedBatches', {
                          count: row.color_names.length,
                        })
                      }}
                    </span>
                  </div>
                  <div
                    v-else-if="!row.errors.length"
                    class="text-sm text-muted-foreground"
                  >
                    {{ $t('model-import.noColors') }}
                  </div>
                </div>
                <Button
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
                  <template #icon
                    ><Eye aria-hidden="true" class="size-4"
                  /></template>
                  {{
                    $t(
                      expanded === modelImportRowKey(row)
                        ? 'model-import.hideContent'
                        : 'model-import.viewContent',
                    )
                  }}
                </Button>
              </div>
              <div
                v-if="expanded === modelImportRowKey(row)"
                class="grid gap-3 bg-muted/30 p-3"
              >
                <p
                  v-for="warning in row.warnings"
                  :key="warning"
                  class="m-0 text-xs text-muted-foreground"
                >
                  {{ warning }}
                </p>
                <ModelImportDetails :item="row" :layout="layout" />
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
    <template #footer>
      <div class="flex flex-wrap items-center justify-end gap-2 pt-1">
        <Button :disabled="saving" @click="dismiss">
          <template #icon><X aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.cancel') }}
        </Button>
        <Button
          type="primary"
          :disabled="!prepared?.batch || problems.length > 0"
          :loading="saving"
          @click="submit"
        >
          <template #icon><Upload aria-hidden="true" class="size-4" /></template
          >{{ $t('model-import.confirm') }}
        </Button>
      </div>
    </template>
  </Modal>
  <Modal
    v-model:open="showProblems"
    centered
    :title="$t('model-import.problemTitle')"
    width="min(600px, calc(100vw - 32px))"
  >
    <p class="my-3 text-sm">{{ $t('model-import.problemHelp') }}</p>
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
      <Button type="primary" @click="showProblems = false">
        <template #icon><Check aria-hidden="true" class="size-4" /></template
        >{{ $t('model-import.acknowledge') }}
      </Button>
    </template>
  </Modal>
</template>
