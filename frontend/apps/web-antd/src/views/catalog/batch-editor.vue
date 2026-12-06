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

import { Eye, RotateCw, SquarePen } from '@vben/icons';
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Descriptions,
  DescriptionsItem,
  Form,
  FormItem,
  Input,
  Select,
  Skeleton,
  Tag,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { getApiErrorCode, getApiMessage } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import {
  describeDraftSource,
  modelOptions,
  ownerOptions,
  variantOptions,
} from './catalog-choices';
import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';
import { basicFields, useCatalogLoad } from './catalog-state';

const props = defineProps<{
  brand?: BrandWorkspace;
  creationBrandOptions?: { disabled: boolean; label: string; value: string }[];
}>();
const emit = defineEmits<{
  saved: [batch: CatalogBatch, editContent: boolean];
}>();
const { error, idempotencyKey, persist, reset, saving, stale } =
  useCatalogEditor();
const editing = shallowRef<CatalogBatch>();
const sourceVariant = shallowRef<{
  brand: BrandWorkspace;
  model: CatalogModel;
  variant: CatalogVariant;
}>();
const fields = reactive<{
  batchCode: string;
  brandId: string;
  manufactureMonth: string | undefined;
  modelId: string | undefined;
  ownerId: string | undefined;
  usage: BatchUsage | undefined;
  variantId: string | undefined;
}>({
  batchCode: '',
  brandId: '',
  manufactureMonth: undefined,
  modelId: undefined,
  ownerId: undefined,
  usage: undefined,
  variantId: undefined,
});
const opened = ref(false);
const reading = ref(false);
const reloaded = ref(false);
const showDefaults = ref(false);
const sourceChanged = ref(false);
let controller: AbortController | undefined;
let initialFields = '';

const modelKey = computed(() =>
  opened.value && !editing.value && fields.brandId && fields.modelId
    ? ([fields.brandId, fields.modelId] as const)
    : undefined,
);
const { data: model } = useCatalogLoad(
  computed(() => (sourceVariant.value ? undefined : modelKey.value)),
  ([id, model], signal) => catalogApi.model(id, model, signal),
);
const defaultsKey = computed(() =>
  modelKey.value && fields.variantId
    ? ([...modelKey.value, fields.variantId] as const)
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
const previewDefaults = computed(() => {
  const result = defaultsResult.value;
  return result &&
    result.modelId === fields.modelId &&
    result.variantId === fields.variantId
    ? result.defaults
    : undefined;
});
const defaultRows = computed(() =>
  basicFields.flatMap((field) => {
    const value = previewDefaults.value?.basic_info[field];
    return value ? [{ field, value }] : [];
  }),
);
watch(previewDefaults, (current) => {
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
const variantChoice = computed(() =>
  editing.value
    ? { label: editing.value.color_name, value: editing.value.variant_id }
    : undefined,
);
const ownerChoice = computed(() =>
  editing.value?.owner
    ? { label: editing.value.owner.display_name, value: editing.value.owner.id }
    : undefined,
);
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
    sourceVariant.value = undefined;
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
  fields.batchCode = batch?.batch_code ?? '';
  fields.brandId =
    batch?.brand_id ?? sourceVariant.value?.brand.id ?? props.brand?.id ?? '';
  fields.manufactureMonth = batch?.manufacture_month;
  fields.modelId = batch?.model_id ?? sourceVariant.value?.model.id;
  fields.ownerId = batch?.owner_id ?? undefined;
  fields.usage = batch?.usage_class;
  fields.variantId = batch?.variant_id ?? sourceVariant.value?.variant.id;
  initialFields = fieldsSnapshot();
}

function open(batch?: CatalogBatch) {
  sourceVariant.value = undefined;
  openForm(batch);
}

function openForVariant(
  brand: BrandWorkspace,
  model: CatalogModel,
  variant: CatalogVariant,
) {
  if (
    brand.status !== 'active' ||
    model.status !== 'active' ||
    variant.status !== 'active' ||
    model.brand_id !== brand.id ||
    variant.brand_id !== brand.id ||
    variant.model_id !== model.id
  ) {
    return;
  }
  sourceVariant.value = { brand, model, variant };
  openForm();
}

function openForm(batch?: CatalogBatch) {
  reset();
  reading.value = false;
  reloaded.value = false;
  sourceChanged.value = false;
  showDefaults.value = false;
  fill(batch);
  modalApi.open();
}

function changeBrand(value: unknown) {
  if (
    editing.value ||
    sourceVariant.value ||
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
  changeVariant();
}

function changeVariant(value?: string) {
  fields.variantId = value;
  error.value = '';
  sourceChanged.value = false;
  reloaded.value = false;
  showDefaults.value = false;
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
        fields.batchCode !== previous.batch_code
          ? fields.batchCode
          : batch.batch_code,
      manufactureMonth:
        fields.manufactureMonth !== previous.manufacture_month
          ? fields.manufactureMonth
          : batch.manufacture_month,
      ownerId:
        (fields.ownerId ?? null) !== previous.owner_id
          ? fields.ownerId
          : (batch.owner_id ?? undefined),
      usage:
        fields.usage !== previous.usage_class
          ? fields.usage
          : batch.usage_class,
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
  const month = fields.manufactureMonth;
  const variantId = fields.variantId;
  const usage = fields.usage;
  const permittedBrand =
    sourceVariant.value?.brand.id === brandId ||
    props.creationBrandOptions?.some(
      (option) => option.value === brandId && !option.disabled,
    );
  if (!brandId || (!batch && !permittedBrand)) {
    error.value = $t('catalog.modelBrandRequired');
    return;
  }
  if (
    !variantId ||
    !usage ||
    !month ||
    !/^\d{4}-(?:0[1-9]|1[0-2])$/.test(month) ||
    !fields.batchCode ||
    fields.batchCode !== fields.batchCode.trim() ||
    /[\p{Cc}\p{Cf}]/u.test(fields.batchCode)
  ) {
    error.value = $t('catalog.batchRequired');
    return;
  }
  const identity = {
    batch_code: fields.batchCode,
    manufacture_month: month,
    owner_id: fields.ownerId ?? null,
    usage_class: usage,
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

  const defaults = previewDefaults.value;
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
    variant_id: variantId,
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

defineExpose({ open, openForVariant });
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
      v-if="error && !sourceChanged"
      :message="error"
      show-icon
      type="error"
    >
      <template v-if="stale" #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Alert
      v-else-if="reloaded && !sourceChanged"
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
            :html-for="editing || sourceVariant ? undefined : 'batch-brand'"
            :label="$t('catalog.brand')"
            :required="!editing"
          >
            <ReadonlyValue
              v-if="editing || sourceVariant"
              :label="$t('catalog.brand')"
              :value="
                sourceVariant?.brand.internal_name ?? brand?.internal_name
              "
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
              v-if="sourceVariant"
              :label="$t('catalog.brandModel')"
              :value="sourceVariant.model.brand_model"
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
                sourceVariant?.model.factory_model ??
                model?.factory_model
              "
              readonly
            />
          </FormItem>
          <FormItem :label="$t('catalog.actualColor')" required>
            <ReadonlyValue
              v-if="sourceVariant"
              :label="$t('catalog.actualColor')"
              :value="sourceVariant.variant.color_name"
            />
            <CatalogPicker
              v-else
              :disabled="!fields.modelId || Boolean(editing)"
              :initial="variantChoice"
              :label="$t('catalog.actualColor')"
              :load="
                (q, signal) =>
                  variantOptions(
                    fields.brandId,
                    fields.modelId ?? '',
                    q,
                    signal,
                  )
              "
              :scope="
                opened && fields.modelId
                  ? `${fields.brandId}:${fields.modelId}`
                  : ''
              "
              :value="fields.variantId"
              @update:value="changeVariant"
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
          <FormItem
            html-for="batch-month"
            :label="$t('catalog.batchMonth')"
            required
          >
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
            :extra="$t('catalog.batchCodeRule')"
            html-for="batch-code"
            :label="$t('catalog.batchCode')"
            required
          >
            <Input
              id="batch-code"
              v-model:value="fields.batchCode"
              :maxlength="120"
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
      <Card
        v-if="!editing"
        :title="$t('catalog.batchDefaults')"
        class="dialog-form-section"
        size="small"
      >
        <p v-if="!defaultsKey" class="text-sm text-muted-foreground">
          {{ $t('catalog.chooseDefaultsScope') }}
        </p>
        <Skeleton v-else-if="defaultsLoading" :paragraph="false" active />
        <Alert
          v-else-if="sourceChanged || defaultsError"
          :message="defaultsError || $t('catalog.defaultsChanged')"
          show-icon
          :type="defaultsError ? 'error' : 'warning'"
        >
          <template #action>
            <Button size="small" @click="reloadDefaults"
              ><template #icon
                ><RotateCw aria-hidden="true" class="size-4" /></template
              >{{ $t('catalog.reload') }}</Button
            >
          </template>
        </Alert>
        <template v-else-if="previewDefaults">
          <p v-if="previewDefaults.source" class="mb-2">
            <Tag color="blue">{{
              describeDraftSource(previewDefaults.source)
            }}</Tag>
          </p>
          <p v-if="!defaultRows.length" class="text-sm text-muted-foreground">
            {{ $t('catalog.noDefaultBasics') }}
          </p>
          <template v-else>
            <div class="flex flex-wrap gap-2">
              <Button
                size="small"
                :aria-expanded="showDefaults"
                @click="showDefaults = !showDefaults"
                ><template #icon
                  ><Eye aria-hidden="true" class="size-4"
                /></template>
                {{
                  $t(
                    showDefaults
                      ? 'catalog.hideDefaults'
                      : 'catalog.viewDefaults',
                  )
                }}
              </Button>
            </div>
            <Descriptions
              v-if="showDefaults"
              class="readonly-descriptions mt-3"
              :column="{ xs: 1, sm: 2 }"
              layout="vertical"
              size="small"
            >
              <DescriptionsItem
                v-for="{ field, value } in defaultRows"
                :key="field"
                :label="$t(`catalog.${field}`)"
              >
                <ReadonlyValue :label="$t(`catalog.${field}`)" :value="value" />
              </DescriptionsItem>
            </Descriptions>
          </template>
        </template>
      </Card>
    </Form>
    <template #prepend-footer>
      <Button
        v-if="!editing"
        class="max-sm:w-full"
        :disabled="saving || defaultsLoading || stale || sourceChanged"
        @click="save(true)"
        ><template #icon
          ><SquarePen aria-hidden="true" class="size-4"
        /></template>
        {{ $t('content-editor.afterCreate') }}
      </Button>
    </template>
  </Modal>
</template>
