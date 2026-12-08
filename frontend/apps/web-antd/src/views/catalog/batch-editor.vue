<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';
import type {
  BatchUsage,
  BatchWrite,
  CatalogBatch,
  CatalogModel,
  CatalogVariant,
} from '#/api/core/catalog';

import {
  computed,
  onScopeDispose,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { RotateCw, SquarePen } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import {
  Alert,
  Button,
  Card,
  DatePicker,
  Form,
  FormItem,
  Input,
  Select,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { getApiErrorCode, getApiMessage } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import BatchColorSelection from './batch-color-selection.vue';
import { modelOptions, ownerOptions } from './catalog-choices';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';
import { useCatalogLoad } from './catalog-state';

const props = defineProps<{
  brand?: BrandWorkspace;
  creationBrandOptions?: { disabled: boolean; label: string; value: string }[];
}>();
const emit = defineEmits<{
  saved: [batch: CatalogBatch, editContent: boolean];
}>();
const { error, idempotencyKey, persist, reset, saving, stale } =
  useCatalogEditor();
const userStore = useUserStore();
const editing = shallowRef<CatalogBatch>();
const sourceModel = shallowRef<{
  brand: BrandWorkspace;
  model: CatalogModel;
  variant?: CatalogVariant;
}>();
const fields = reactive<{
  batchCode: string;
  brandId: string;
  manufactureMonth: string | undefined;
  modelId: string | undefined;
  newColors: string[];
  ownerId: string | undefined;
  usage: BatchUsage | undefined;
  variantIds: string[];
}>({
  batchCode: '',
  brandId: '',
  manufactureMonth: undefined,
  modelId: undefined,
  newColors: [],
  ownerId: undefined,
  usage: undefined,
  variantIds: [],
});
const opened = ref(false);
const reading = ref(false);
const reloaded = ref(false);
const sourceChanged = ref(false);
let controller: AbortController | undefined;
let initialFields = '';

const modelKey = computed(() =>
  opened.value && !editing.value && fields.brandId && fields.modelId
    ? ([fields.brandId, fields.modelId] as const)
    : undefined,
);
const { data: model } = useCatalogLoad(
  computed(() => (sourceModel.value ? undefined : modelKey.value)),
  ([id, model], signal) => catalogApi.model(id, model, signal),
);
const defaultsKey = computed(() =>
  modelKey.value
    ? ([
        ...modelKey.value,
        fields.variantIds.length === 1 ? fields.variantIds[0] : undefined,
      ] as const)
    : undefined,
);
const {
  data: defaultsResult,
  error: defaultsError,
  loading: defaultsLoading,
  reload: reloadDefaults,
} = useCatalogLoad(defaultsKey, async ([id, modelId, variantId], signal) => ({
  defaults: await catalogApi.batchDefaults(id, modelId, variantId, signal),
  modelId,
  variantId,
}));
const selectedDefaults = computed(() => {
  const result = defaultsResult.value;
  return result &&
    result.modelId === fields.modelId &&
    result.variantId === defaultsKey.value?.[2]
    ? result.defaults
    : undefined;
});
watch(selectedDefaults, (current) => {
  if (current && sourceChanged.value) {
    sourceChanged.value = false;
    reloaded.value = true;
    error.value = '';
  }
});
const modelChoice = computed(() =>
  editing.value
    ? { label: editing.value.brand_model, value: editing.value.model_id }
    : undefined,
);
const initialColors = computed(() => {
  const batch = editing.value;
  if (batch) {
    const ids =
      batch.variant_ids ?? (batch.variant_id ? [batch.variant_id] : []);
    const names =
      batch.color_names ?? (batch.color_name ? [batch.color_name] : []);
    return ids.map((id, index) => ({ label: names[index] ?? id, value: id }));
  }
  const variant = sourceModel.value?.variant;
  return variant ? [{ label: variant.color_name, value: variant.id }] : [];
});
const ownerChoice = computed(() => {
  if (editing.value) {
    const owner = editing.value.owner;
    return owner ? { label: owner.display_name, value: owner.id } : undefined;
  }
  const user = userStore.userInfo;
  return user
    ? { label: user.realName || user.username, value: user.userId }
    : undefined;
});
const usageOptions = computed(() => [
  { value: 'production', label: $t('catalog.production') },
  { value: 'test', label: $t('catalog.test') },
]);

const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onClickOutside() {
    dismissOutside();
  },
  onClosed() {
    sourceModel.value = undefined;
    fill();
    reset();
  },
  onConfirm: () => save(),
  onOpenChange(open) {
    opened.value = open;
    if (!open) controller?.abort();
  },
});
const dismissOutside = useDialogDismiss({
  close: () => modalApi.close(),
  isBusy: () => saving.value,
  isDirty: () => fieldsSnapshot() !== initialFields,
});

onScopeDispose(() => controller?.abort());

function fieldsSnapshot() {
  return JSON.stringify({
    ...fields,
    manufactureMonth: fields.manufactureMonth || undefined,
  });
}

function fill(batch?: CatalogBatch) {
  editing.value = batch;
  const imported =
    !batch && sourceModel.value?.variant?.batch_count === 0
      ? sourceModel.value.model
      : undefined;
  fields.batchCode = batch?.batch_code ?? imported?.import_batch_code ?? '';
  fields.brandId =
    batch?.brand_id ?? sourceModel.value?.brand.id ?? props.brand?.id ?? '';
  fields.manufactureMonth =
    batch?.manufacture_month ?? imported?.import_manufacture_month ?? undefined;
  fields.modelId = batch?.model_id ?? sourceModel.value?.model.id;
  fields.ownerId = batch
    ? (batch.owner_id ?? undefined)
    : userStore.userInfo?.userId;
  fields.usage = batch?.usage_class ?? 'production';
  fields.variantIds = initialColors.value.map((item) => item.value);
  fields.newColors = [];
  initialFields = fieldsSnapshot();
}

function open(batch?: CatalogBatch) {
  sourceModel.value = undefined;
  openForm(batch);
}

function openForModel(
  brand: BrandWorkspace,
  model: CatalogModel,
  variant?: CatalogVariant,
) {
  if (
    brand.status !== 'active' ||
    model.status !== 'active' ||
    model.brand_id !== brand.id ||
    (variant &&
      (variant.status !== 'active' ||
        variant.brand_id !== brand.id ||
        variant.model_id !== model.id))
  ) {
    return;
  }
  sourceModel.value = { brand, model, ...(variant && { variant }) };
  openForm();
}

function openForm(batch?: CatalogBatch) {
  reset();
  reading.value = false;
  reloaded.value = false;
  sourceChanged.value = false;
  fill(batch);
  modalApi.open();
}

function changeBrand(value: unknown) {
  if (
    editing.value ||
    sourceModel.value ||
    typeof value !== 'string' ||
    value === fields.brandId ||
    !props.creationBrandOptions?.some(
      (option) => option.value === value && !option.disabled,
    )
  ) {
    return;
  }
  fields.brandId = value;
  changeModel();
  reset();
}

function changeModel(value?: string) {
  if (fields.modelId === value) return;
  fields.modelId = value;
  fields.variantIds = [];
  fields.newColors = [];
  error.value = '';
  sourceChanged.value = false;
  reloaded.value = false;
}

async function reload() {
  if (!editing.value || reading.value) return;
  const previous = editing.value;
  controller?.abort();
  const request = new AbortController();
  controller = request;
  reading.value = true;
  try {
    const batch = await catalogApi.batch(
      previous.brand_id,
      previous.id,
      request.signal,
    );
    if (request.signal.aborted) return;
    const edits = {
      batchCode:
        !batch.qr_identity_locked &&
        fields.batchCode !== (previous.batch_code ?? '')
          ? fields.batchCode
          : (batch.batch_code ?? ''),
      manufactureMonth:
        fields.manufactureMonth !== (previous.manufacture_month ?? undefined)
          ? fields.manufactureMonth
          : (batch.manufacture_month ?? undefined),
      newColors: [...fields.newColors],
      ownerId:
        (fields.ownerId ?? null) !== previous.owner_id
          ? fields.ownerId
          : (batch.owner_id ?? undefined),
      usage:
        fields.usage !== previous.usage_class
          ? fields.usage
          : batch.usage_class,
      variantIds:
        JSON.stringify(fields.variantIds) !==
        JSON.stringify(initialColors.value.map((item) => item.value))
          ? [...fields.variantIds]
          : (batch.variant_ids ?? (batch.variant_id ? [batch.variant_id] : [])),
    };
    fill(batch);
    Object.assign(fields, edits);
    reloaded.value = true;
    reset();
  } catch (reason) {
    if (!request.signal.aborted)
      error.value = getApiMessage(reason, $t('catalog.loadFailed'));
  } finally {
    if (!request.signal.aborted) reading.value = false;
  }
}

async function save(editContent = false) {
  if (reading.value) return;
  const batch = editing.value;
  const brandId = fields.brandId;
  const modelId = fields.modelId;
  const month = fields.manufactureMonth;
  const variantId =
    fields.variantIds.length === 1 ? fields.variantIds[0] : undefined;
  const usage = fields.usage;
  const permittedBrand =
    sourceModel.value?.brand.id === brandId ||
    props.creationBrandOptions?.some(
      (option) => option.value === brandId && !option.disabled,
    );
  if (!brandId || (!batch && !permittedBrand)) {
    error.value = $t('catalog.modelBrandRequired');
    return;
  }
  if (
    !modelId ||
    !usage ||
    (month && !/^\d{4}-(?:0[1-9]|1[0-2])$/.test(month)) ||
    fields.batchCode !== fields.batchCode.trim() ||
    /[\p{Cc}\p{Cf}]/u.test(fields.batchCode)
  ) {
    error.value = $t('catalog.batchRequired');
    return;
  }
  const identity = {
    batch_code: fields.batchCode || null,
    manufacture_month: month || null,
    new_color_names: fields.newColors,
    owner_id: fields.ownerId ?? null,
    usage_class: usage,
    variant_ids: fields.variantIds,
  };
  const onSaved = (saved: CatalogBatch) => {
    modalApi.close();
    emit('saved', saved, !batch && editContent);
  };
  if (batch) {
    const data: BatchWrite = identity;
    await persist(
      () => catalogApi.updateBatch(batch.brand_id, batch, data),
      onSaved,
    );
    return;
  }

  const defaults = selectedDefaults.value;
  if (
    !defaults ||
    defaultsLoading.value ||
    defaultsError.value ||
    sourceChanged.value
  ) {
    error.value = $t('catalog.defaultsRequired');
    return;
  }
  const input = {
    ...identity,
    expected_source_revision_id: defaults.source?.revision_id ?? null,
    model_id: modelId,
    variant_id: variantId ?? null,
  };
  await persist(async () => {
    try {
      return await catalogApi.createBatch(
        brandId,
        input,
        idempotencyKey({ brandId, ...input }),
      );
    } catch (reason) {
      if (getApiErrorCode(reason) === 'DEFAULT_SOURCE_CHANGED') {
        sourceChanged.value = true;
        reloaded.value = false;
      }
      throw reason;
    }
  }, onSaved);
}

defineExpose({ open, openForModel });
</script>

<template>
  <Modal
    class="w-[min(900px,calc(100vw-2rem))]"
    animation-type="scale"
    centered
    open-auto-focus
    :fullscreen-button="false"
    :z-index="1000"
    content-class="space-y-3 px-4 py-5 sm:px-6"
    footer-class="flex-wrap! gap-2 px-4"
    :confirm-text="$t('catalog.saveDraft')"
    :loading="reading"
    :confirm-loading="defaultsLoading"
    :show-confirm-button="!stale && !sourceChanged"
    :submitting="saving"
    :title="
      $t(editing ? 'content-editor.batchIdentityEdit' : 'catalog.createBatch')
    "
  >
    <p class="text-sm text-muted-foreground">
      {{ $t('catalog.batchDescriptionEditor') }}
    </p>
    <Alert
      v-if="!editing && (sourceChanged || defaultsError)"
      :message="defaultsError || $t('catalog.defaultsChanged')"
      show-icon
      :type="defaultsError ? 'error' : 'warning'"
    >
      <template #action>
        <Button size="small" :loading="defaultsLoading" @click="reloadDefaults">
          <template #icon>
            <RotateCw aria-hidden="true" class="size-4" />
          </template>
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </Alert>
    <Alert v-else-if="error" :message="error" show-icon type="error">
      <template v-if="stale" #action>
        <Button size="small" @click="reload">
          <template #icon>
            <RotateCw aria-hidden="true" class="size-4" />
          </template>
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </Alert>
    <Alert
      v-else-if="reloaded"
      :message="$t('catalog.reloadedWithEdits')"
      show-icon
      type="info"
    />
    <Form
      class="flex flex-col gap-4"
      :disabled="reading || saving || stale"
      layout="vertical"
      @finish="save()"
    >
      <Card
        :title="$t('catalog.ownership')"
        class="dialog-form-section"
        size="small"
      >
        <div class="dialog-form-fields sm:grid-cols-2">
          <FormItem
            :html-for="editing || sourceModel ? undefined : 'batch-brand'"
            :label="$t('catalog.brand')"
            :required="!editing"
          >
            <ReadonlyValue
              v-if="editing || sourceModel"
              :label="$t('catalog.brand')"
              :value="sourceModel?.brand.internal_name ?? brand?.internal_name"
            />
            <Select
              v-else
              id="batch-brand"
              :options="creationBrandOptions"
              :placeholder="$t('catalog.brand')"
              :value="fields.brandId || undefined"
              @change="changeBrand"
            />
          </FormItem>
          <FormItem :label="$t('catalog.brandModel')" required>
            <ReadonlyValue
              v-if="sourceModel"
              :label="$t('catalog.brandModel')"
              :value="sourceModel.model.brand_model"
            />
            <CatalogPicker
              v-else
              :disabled="!fields.brandId || Boolean(editing)"
              :initial="modelChoice"
              :label="$t('catalog.brandModel')"
              :load="(q, signal) => modelOptions(fields.brandId, q, signal)"
              :scope="opened ? fields.brandId : ''"
              :value="fields.modelId"
              @update:value="changeModel"
            />
          </FormItem>
          <FormItem
            html-for="batch-factory"
            :label="$t('catalog.factoryModel')"
          >
            <Input
              id="batch-factory"
              :value="
                editing?.factory_model ??
                sourceModel?.model.factory_model ??
                model?.factory_model
              "
              readonly
            />
          </FormItem>
          <FormItem
            :label="
              $t(editing ? 'catalog.actualColor' : 'catalog.batchColorOptional')
            "
          >
            <BatchColorSelection
              v-if="opened"
              v-model:added="fields.newColors"
              v-model:selected="fields.variantIds"
              :brand-id="fields.brandId"
              :disabled="saving"
              :initial="initialColors"
              :model-id="fields.modelId"
            />
          </FormItem>
        </div>
      </Card>
      <Card
        :title="$t('catalog.batchIdentity')"
        class="dialog-form-section"
        size="small"
      >
        <div class="dialog-form-fields sm:grid-cols-2">
          <FormItem html-for="batch-month" :label="$t('catalog.batchMonth')">
            <DatePicker
              id="batch-month"
              v-model:value="fields.manufactureMonth"
              class="w-full"
              :placeholder="$t('catalog.batchMonth')"
              format="YYYY-MM"
              picker="month"
              value-format="YYYY-MM"
            />
          </FormItem>
          <FormItem
            :extra="
              $t(
                editing?.qr_identity_locked
                  ? 'catalog.batchCodeLocked'
                  : 'catalog.batchCodeRule',
              )
            "
            html-for="batch-code"
            :label="$t('catalog.batchCode')"
          >
            <Input
              id="batch-code"
              v-model:value="fields.batchCode"
              :maxlength="120"
              :readonly="editing?.qr_identity_locked"
            />
          </FormItem>
          <FormItem :label="$t('catalog.batchOwner')">
            <CatalogPicker
              v-model:value="fields.ownerId"
              :initial="ownerChoice"
              :label="$t('catalog.batchOwner')"
              :load="ownerOptions"
              :scope="opened ? 'batch-owners' : ''"
            />
          </FormItem>
          <FormItem
            html-for="batch-usage"
            :label="$t('catalog.usage')"
            required
          >
            <Select
              id="batch-usage"
              v-model:value="fields.usage"
              :options="usageOptions"
            />
          </FormItem>
        </div>
      </Card>
    </Form>
    <template #prepend-footer>
      <Button
        v-if="!editing"
        class="max-sm:w-full"
        :disabled="saving || defaultsLoading || stale || sourceChanged"
        @click="save(true)"
      >
        <template #icon>
          <SquarePen aria-hidden="true" class="size-4" />
        </template>
        {{ $t('content-editor.afterCreate') }}
      </Button>
    </template>
  </Modal>
</template>
