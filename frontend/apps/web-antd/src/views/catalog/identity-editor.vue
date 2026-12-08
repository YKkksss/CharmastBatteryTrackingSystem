<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';
import type { CatalogModel, CatalogVariant } from '#/api/core/catalog';

import { computed, onScopeDispose, reactive, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { Plus, RotateCw } from '@vben/icons';
import {
  Alert,
  Button,
  Card,
  Form,
  FormItem,
  Input,
  Select,
  Tag,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { contentApi } from '#/api/core/product-content';
import { getApiMessage } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useCatalogEditor } from './catalog-editor-state';
import CatalogPicker from './catalog-picker.vue';

type Item = CatalogModel | CatalogVariant;

const props = defineProps<{
  brand?: BrandWorkspace | undefined;
  modelCreationBrandOptions?: {
    disabled: boolean;
    label: string;
    value: string;
  }[];
  model?: CatalogModel | undefined;
}>();
const emit = defineEmits<{
  saved: [brandId: string, createdModelId?: string];
}>();
const { error, idempotencyKey, persist, reset, saving, stale } =
  useCatalogEditor();
const editing = shallowRef<Item>();
const colorInput = ref('');
const fields = reactive<{
  brandId: string | undefined;
  colorNames: string[];
  factory: string;
  key: string;
  name: string;
  templateId: string | undefined;
}>({
  brandId: undefined,
  colorNames: [],
  factory: '',
  key: '',
  name: '',
  templateId: undefined,
});
const reading = ref(false);
const choosingBrand = computed(() => !props.model && !editing.value);
const modelNameLocked = computed(() => {
  const item = editing.value;
  return item && 'model_key' in item ? item.qr_identity_locked : false;
});
const title = computed(() =>
  $t(
    props.model
      ? editing.value
        ? 'catalog.editColor'
        : 'catalog.addColor'
      : editing.value
        ? 'catalog.editModel'
        : 'catalog.addModel',
  ),
);
let controller: AbortController | undefined;
let initialFields = '';
let createdModel: { brandId: string; id: string } | undefined;

function fill(item?: Item) {
  editing.value = item;
  fields.brandId = props.brand?.id;
  fields.colorNames = [];
  colorInput.value = '';
  fields.templateId = undefined;
  fields.key = item
    ? 'color_key' in item
      ? item.color_key
      : item.model_key
    : '';
  fields.name = item
    ? 'color_name' in item
      ? item.color_name
      : item.brand_model
    : '';
  fields.factory = item && 'factory_model' in item ? item.factory_model : '';
  initialFields = JSON.stringify(fields);
}

const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onClickOutside() {
    dismissOutside();
  },
  onClosed() {
    fill();
    reset();
    const created = createdModel;
    createdModel = undefined;
    if (created) emit('saved', created.brandId, created.id);
  },
  onConfirm: save,
  onOpenChange(open) {
    if (!open) controller?.abort();
  },
});
const dismissOutside = useDialogDismiss({
  close: () => modalApi.close(),
  isBusy: () => saving.value,
  isDirty: () =>
    Boolean(colorInput.value.trim()) ||
    JSON.stringify(fields) !== initialFields,
});

onScopeDispose(() => controller?.abort());

function open(item?: Item) {
  reset();
  reading.value = false;
  fill(item);
  modalApi.open();
}

function changeBrand(value: unknown) {
  const brandId = typeof value === 'string' ? value : undefined;
  if (fields.brandId === brandId) return;
  fields.brandId = brandId;
  fields.templateId = undefined;
}

function initialColorNames() {
  return [
    ...new Set(
      [...fields.colorNames, ...colorInput.value.split(/[,，、;；\r\n]/u)]
        .map((name) => name.trim())
        .filter(Boolean),
    ),
  ];
}

function addInitialColors(event?: KeyboardEvent) {
  if (event?.isComposing) return;
  event?.preventDefault();
  fields.colorNames = initialColorNames();
  colorInput.value = '';
}

function pasteInitialColors(event: ClipboardEvent) {
  const value = event.clipboardData?.getData('text');
  if (!value || !/[\r\n]/u.test(value)) return;
  event.preventDefault();
  colorInput.value = `${colorInput.value}\n${value}`;
  addInitialColors();
}

async function reload() {
  const brand = props.brand;
  if (!brand || !editing.value || reading.value) return;
  const item = editing.value;
  controller?.abort();
  const request = new AbortController();
  controller = request;
  reading.value = true;
  try {
    const updated =
      'model_id' in item
        ? await catalogApi.variant(
            brand.id,
            item.model_id,
            item.id,
            request.signal,
          )
        : await catalogApi.model(brand.id, item.id, request.signal);
    if (request.signal.aborted) return;
    fill(updated);
    reset();
  } catch (reason) {
    if (!request.signal.aborted)
      error.value = getApiMessage(reason, $t('catalog.loadFailed'));
  } finally {
    if (!request.signal.aborted) reading.value = false;
  }
}

async function save() {
  if (reading.value) return;
  const name = fields.name.trim();
  const factory = fields.factory.trim();
  const key = fields.key.trim();
  const model = props.model;
  const item = editing.value;
  const brandId = choosingBrand.value ? fields.brandId : props.brand?.id;
  if (
    !brandId ||
    (choosingBrand.value &&
      !props.modelCreationBrandOptions?.some(
        (option) => option.value === brandId && !option.disabled,
      ))
  ) {
    error.value = $t('catalog.modelBrandRequired');
    return;
  }
  if (!name) {
    error.value = $t(model ? 'catalog.requiredColor' : 'catalog.modelRequired');
    return;
  }
  if (!item && key && !/^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$/.test(key)) {
    error.value = $t('catalog.keyRule');
    return;
  }
  const colorNames = initialColorNames();
  if (
    choosingBrand.value &&
    (colorNames.length > 100 ||
      colorNames.some((color) => [...color].length > 120))
  ) {
    error.value = $t('catalog.initialColorsLimit');
    return;
  }
  await persist<Item>(
    () => {
      if (model) {
        const data = {
          color_name: name,
          ...(key && !item ? { color_key: key } : {}),
        };
        return item && 'color_key' in item
          ? catalogApi.updateVariant(brandId, item, data)
          : catalogApi.createVariant(
              brandId,
              model.id,
              data,
              idempotencyKey(data),
            );
      }
      const data = {
        brand_model: name,
        factory_model: factory,
        ...(choosingBrand.value && colorNames.length
          ? { color_names: colorNames }
          : {}),
        ...(key && !item ? { model_key: key } : {}),
        ...(choosingBrand.value && fields.templateId
          ? { product_template_id: fields.templateId }
          : {}),
      };
      return item && 'model_key' in item
        ? catalogApi.updateModel(brandId, item, data)
        : catalogApi.createModel(
            brandId,
            data,
            idempotencyKey({ brandId, ...data }),
          );
    },
    (saved) => {
      if (!model && !item) createdModel = { brandId, id: saved.id };
      modalApi.close();
      if (model || item) emit('saved', brandId);
    },
  );
}

defineExpose({ open });
</script>

<template>
  <Modal
    class="w-[min(640px,calc(100vw-2rem))]"
    animation-type="scale"
    centered
    open-auto-focus
    :fullscreen-button="false"
    :z-index="1000"
    content-class="space-y-3 px-4 py-5 sm:px-6"
    :confirm-text="$t(model ? 'catalog.saveColor' : 'catalog.saveModel')"
    :loading="reading"
    :show-confirm-button="!stale"
    :submitting="saving"
    :title="title"
  >
    <p class="text-sm text-muted-foreground">
      {{ $t(model ? 'catalog.colorDescription' : 'catalog.stableIdentity') }}
    </p>
    <Alert v-if="error" :message="error" show-icon type="error">
      <template v-if="stale" #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Form
      class="flex flex-col gap-4"
      :disabled="reading || saving || stale"
      layout="vertical"
      @finish="save"
    >
      <Card
        :title="$t(model ? 'catalog.colorAssignment' : 'catalog.modelIdentity')"
        class="dialog-form-section"
        size="small"
      >
        <div class="dialog-form-fields sm:grid-cols-2">
          <FormItem
            html-for="identity-brand"
            :label="$t('catalog.brand')"
            :required="choosingBrand"
          >
            <Select
              v-if="choosingBrand"
              id="identity-brand"
              :options="modelCreationBrandOptions"
              :placeholder="$t('catalog.brand')"
              :value="fields.brandId"
              @change="changeBrand"
            />
            <Input
              v-else
              id="identity-brand"
              :value="brand?.internal_name"
              readonly
            />
          </FormItem>
          <FormItem
            html-for="identity-parent"
            :label="$t(model ? 'catalog.brandModel' : 'catalog.factoryModel')"
          >
            <Input
              v-if="model"
              id="identity-parent"
              :value="model.brand_model"
              readonly
            />
            <Input
              v-else
              id="identity-parent"
              v-model:value="fields.factory"
              :maxlength="120"
              :placeholder="$t('catalog.optionalInput')"
            />
          </FormItem>
          <FormItem
            :extra="
              modelNameLocked ? $t('catalog.brandModelLocked') : undefined
            "
            html-for="identity-name"
            :label="$t(model ? 'catalog.colorName' : 'catalog.brandModel')"
            required
          >
            <Input
              id="identity-name"
              v-model:value="fields.name"
              :maxlength="120"
              :readonly="modelNameLocked"
            />
          </FormItem>
          <FormItem
            :extra="editing ? undefined : $t('catalog.keyHint')"
            html-for="identity-key"
            :label="$t(model ? 'catalog.colorKey' : 'catalog.modelKey')"
          >
            <Input
              id="identity-key"
              v-model:value="fields.key"
              :maxlength="120"
              :readonly="Boolean(editing)"
            />
          </FormItem>
        </div>
        <FormItem
          v-if="choosingBrand"
          :extra="$t('catalog.initialColorsHint')"
          :label="$t('catalog.initialColors')"
          class="mb-0 mt-4"
          html-for="identity-initial-colors"
        >
          <div class="flex flex-wrap items-center gap-2">
            <Input
              id="identity-initial-colors"
              v-model:value="colorInput"
              :aria-label="$t('catalog.initialColors')"
              :placeholder="$t('catalog.initialColorsPlaceholder')"
              class="min-w-0 flex-[1_1_10rem]"
              @paste="pasteInitialColors"
              @press-enter="addInitialColors"
            />
            <Button :disabled="!colorInput.trim()" @click="addInitialColors()">
              <template #icon
                ><Plus aria-hidden="true" class="size-4"
              /></template>
              {{ $t('catalog.addColor') }}
            </Button>
          </div>
          <div
            v-if="fields.colorNames.length"
            class="mt-2 flex flex-wrap gap-2"
          >
            <Tag
              v-for="color in fields.colorNames"
              :key="color"
              class="!m-0 max-w-full break-all whitespace-normal"
              closable
              @close="
                fields.colorNames = fields.colorNames.filter(
                  (name) => name !== color,
                )
              "
            >
              {{ color }}
            </Tag>
          </div>
        </FormItem>
      </Card>
      <Card
        :title="$t('catalog.inherit')"
        class="dialog-form-section"
        size="small"
      >
        <FormItem
          v-if="choosingBrand"
          class="mb-0"
          :extra="$t('catalog.copyProductTemplateHelp')"
          :label="$t('catalog.optionalProductTemplate')"
        >
          <CatalogPicker
            v-model:value="fields.templateId"
            :disabled="!fields.brandId || saving"
            :label="$t('content-editor.chooseTemplate')"
            :load="
              (query, signal) =>
                contentApi.templateOptions(fields.brandId!, query, signal)
            "
            :scope="fields.brandId ?? ''"
          />
        </FormItem>
        <ReadonlyValue
          v-else
          :label="$t('catalog.inherit')"
          :value="model?.brand_model ?? $t('catalog.brandTemplate')"
        />
      </Card>
    </Form>
  </Modal>
</template>
