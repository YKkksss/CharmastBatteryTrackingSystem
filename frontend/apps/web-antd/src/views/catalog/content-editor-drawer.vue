<script lang="ts" setup>
import type { BatchAttachment } from '#/api/core/files';
import type {
  BatchContentDraft,
  ContentInput,
  ContentLayout,
  Labelled,
  ModelContentDraft,
  ModelContentInput,
  ModelNames,
  ProductContent,
  ProductTemplate,
  TemplateDraft,
} from '#/api/core/product-content';

import {
  computed,
  h,
  nextTick,
  onScopeDispose,
  ref,
  shallowRef,
  useId,
  useTemplateRef,
  watch,
} from 'vue';
import { useRouter } from 'vue-router';

import { useVbenDrawer } from '@vben/common-ui';
import {
  ArrowDown,
  ArrowUp,
  Eye,
  Monitor,
  Plus,
  RotateCw,
  Save,
  Smartphone,
  SquareMinus,
  SquarePen,
  Trash2,
} from '@vben/icons';
import { useI18n } from '@vben/locales';

import { useElementSize } from '@vueuse/core';
import {
  Alert,
  Button,
  Form,
  FormItem,
  Input,
  Modal,
  Select,
  Skeleton,
  Space,
  TabPane,
  Tabs,
  Tag,
  theme,
  Tooltip,
} from 'ant-design-vue';

import { getBrandProfileApi } from '#/api/core/brands';
import { contentApi } from '#/api/core/product-content';
import { getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { describeDraftSource } from './catalog-choices';
import { useCatalogEditor } from './catalog-editor-state';
import { useCatalogLoad } from './catalog-state';
import {
  belongsToContentRole,
  contentAttachmentRole,
} from './content-attachment-role';
import { contentLanguageOptions } from './content-languages';
import ContentSectionForm from './content-section-form.vue';
import ModelIdentificationFields from './model-identification-fields.vue';

interface TargetBrand {
  brandCode: string;
  brandId: string;
  brandName: string;
  readonly?: boolean;
}

type Target = TargetBrand &
  ({ id: string; mode: 'batch' | 'model' } | { id?: string; mode: 'template' });

const props = defineProps<{ embedded?: boolean }>();
const emit = defineEmits<{ saved: [] }>();
const templateTabs = [
  {
    key: 'identification',
    label: 'content-editor.identificationManufacturing',
    sections: ['summary', 'basic', 'manufacturer', 'representative'],
  },
  {
    key: 'specifications',
    label: 'content-editor.specificationsOperation',
    sections: ['specifications'],
  },
  {
    key: 'materials',
    label: 'content-editor.materialsEnvironment',
    sections: ['composition', 'substances', 'waste'],
  },
  {
    key: 'safety',
    label: 'content-editor.safetyCompliance',
    sections: ['extinguishing', 'safety', 'category', 'declaration', 'reports'],
  },
];
const sectionTab = new Map(
  templateTabs.flatMap(({ key, sections }) =>
    sections.map((section) => [section, key] as const),
  ),
);
const ungroupedTabs = [{ key: 'ungrouped', label: '', sections: [] }];
const router = useRouter();
const { locale } = useI18n();
const { token } = theme.useToken();
const target = shallowRef<Target>();
const templateMode = computed(() => target.value?.mode === 'template');
const activeTemplateTab = ref('identification');
const selectedSection = ref('basic');
const templateName = ref('');
const templateDescription = ref('');
const templateFieldsId = useId();
const form = ref<
  Omit<ContentInput, 'attachments'> & { attachments: BatchAttachment[] }
>();
const batch = shallowRef<BatchContentDraft['batch']>();
const model = shallowRef<ModelContentDraft['model']>();
const modelNames = ref<ModelNames>();
const initialModelIdentity = shallowRef<ModelContentInput['model_identity']>();
const hasSavedModelContent = ref(false);
const template = shallowRef<ProductTemplate>();
const version = ref(0);
const baseline = ref('');
const mode = ref<'desktop' | 'mobile'>('mobile');
const html = ref('');
const previewError = ref('');
const previewLoading = ref(false);
const previewRefresh = ref(0);
const previewContainer = useTemplateRef('previewContainer');
const frame = useTemplateRef('frame');
const { width, height } = useElementSize(previewContainer);
const viewport = computed(() => (mode.value === 'mobile' ? 390 : 1440));
const scale = computed(() =>
  Math.min(1, (width.value || viewport.value) / viewport.value),
);
let trigger: HTMLElement | undefined;
let bypassDiscard = false;
let scrollTop = 0;
let sectionConfirmation: ReturnType<typeof Modal.confirm> | undefined;
let launchingPreview = false;
onScopeDispose(closeSectionConfirmation);

const { error, idempotencyKey, persist, reset, saving, stale } =
  useCatalogEditor();
const resources = useCatalogLoad(target, async (record, signal) => {
  const getDraft = {
    batch: contentApi.batch,
    model: contentApi.model,
    template: contentApi.template,
  }[record.mode];
  const [layout, loaded, profile] = await Promise.all([
    contentApi.layout(signal),
    record.id ? getDraft(record.brandId, record.id, signal) : undefined,
    record.mode === 'model'
      ? getBrandProfileApi(record.brandId, signal)
      : undefined,
  ]);
  return {
    layout,
    loaded,
    publicBrandName: profile?.public_name || record.brandCode,
  };
});
const layout = computed(() => resources.data.value?.layout);
const payload = computed<ContentInput | undefined>(() => {
  if (!form.value) return undefined;
  const { attachments, ...data } = form.value;
  return {
    ...data,
    attachments: attachments.map(
      ({
        description,
        display_name,
        file_version_id,
        grant_id,
        role,
        slot_key,
        visible,
      }) => ({
        description,
        display_name: display_name.trim(),
        file_version_id,
        grant_id,
        ...(role ? { role } : {}),
        slot_key,
        visible,
      }),
    ),
  };
});
const previewSignature = computed(() => JSON.stringify(payload.value));
const signature = computed(() =>
  JSON.stringify([
    previewSignature.value,
    templateName.value,
    templateDescription.value,
  ]),
);
const contentChanged = computed(() =>
  Boolean(form.value && baseline.value && signature.value !== baseline.value),
);
const modelIdentityChange = computed(() => {
  const initial = initialModelIdentity.value;
  const names = modelNames.value;
  if (!names || !initial) return undefined;
  const brandModel = names.brand_model.trim();
  const factoryModel = names.factory_model.trim();
  if (
    brandModel === initial.brand_model &&
    factoryModel === initial.factory_model
  )
    return undefined;
  return {
    brand_model: brandModel,
    factory_model: factoryModel,
    version: initial.version,
  };
});
const changed = computed(() =>
  Boolean(form.value && (contentChanged.value || modelIdentityChange.value)),
);
const readOnly = computed(() =>
  Boolean(target.value?.readonly || model.value?.status === 'archived'),
);
const editorDisabled = computed(() =>
  Boolean(readOnly.value || saving.value || stale.value),
);
const previewModelIdentity = computed<ModelNames | undefined>(() => {
  const initial = initialModelIdentity.value;
  const edited = modelIdentityChange.value;
  if (!initial || !edited) return undefined;
  return {
    brand_model: edited.brand_model || initial.brand_model,
    factory_model: edited.factory_model || initial.factory_model,
  };
});
const source = computed(() =>
  batch.value?.source ? describeDraftSource(batch.value.source) : '',
);
const editorIdentity = computed((): Record<string, string> | undefined => {
  const record = batch.value;
  if (!record) return undefined;
  return {
    batch_code: record.batch_code,
    color: record.color_name,
    manufacture_month: record.manufacture_month,
    brand_name: target.value?.brandName ?? '',
    factory_model: record.factory_model,
    model: record.brand_model,
  };
});
const nav = computed(() => {
  const draft = form.value?.content;
  if (!draft || !layout.value) return [];
  const isModel = target.value?.mode === 'model';
  const labels = new Map(
    layout.value.sections.map((entry) => [
      entry.key,
      {
        label:
          draft.sections[entry.key]?.title.trim() ||
          (isModel && entry.key === 'basic'
            ? $t('content-editor.identificationManufacturing')
            : displayLabel(entry)),
        visible: draft.sections[entry.key]?.visible,
      },
    ]),
  );
  for (const item of draft.custom_sections)
    labels.set(item.id, {
      label: item.title.trim() || $t('content-editor.addSection'),
      visible: item.visible,
    });
  const entries = ['summary', ...draft.order].flatMap((key, position) => {
    const item = labels.get(key);
    const number =
      position === 0 ? undefined : String(position).padStart(2, '0');
    return item ? [{ key, number, ...item }] : [];
  });
  if (isModel && !draft.order.includes('basic')) {
    entries.splice(1, 0, {
      key: 'basic',
      label: $t('content-editor.identificationManufacturing'),
      number: undefined,
      visible: undefined,
    });
  }
  return entries;
});
const visibleNav = computed(() =>
  templateMode.value
    ? nav.value.filter((item) => {
        const tab = sectionTab.get(item.key);
        return !tab || tab === activeTemplateTab.value;
      })
    : nav.value,
);
const sectionMoveActions = computed(() => {
  const order = form.value?.content.order ?? [];
  const index = order.indexOf(selectedSection.value);
  return [
    {
      icon: ArrowUp,
      label: $t('content-editor.moveSectionUp'),
      offset: -1,
      disabled: index <= 0,
    },
    {
      icon: ArrowDown,
      label: $t('content-editor.moveSectionDown'),
      offset: 1,
      disabled: index < 0 || index >= order.length - 1,
    },
  ];
});

const dismissOutside = useDialogDismiss({
  isDirty: () => changed.value,
  isBusy: () => saving.value,
  close: closeWithoutDiscard,
});

const [Drawer, api] = useVbenDrawer({
  onBeforeClose() {
    if (saving.value) return false;
    if (!changed.value || bypassDiscard) return true;
    return confirmDiscard();
  },
  onClickOutside: dismissOutside,
  onClosed() {
    clear();
    if (trigger?.isConnected && trigger.getClientRects().length)
      trigger.focus({ preventScroll: true });
    trigger = undefined;
  },
  onConfirm: save,
});

function displayLabel(item: Labelled) {
  return locale.value === 'zh-CN' ? item.zh : item.en;
}

function completeContent(
  shape: ContentLayout,
  loaded?: Partial<ProductContent>,
): ProductContent {
  const sections: ProductContent['sections'] = {};
  const removed = new Set(loaded?.removed_sections);
  for (const descriptor of shape.sections) {
    if (removed.has(descriptor.key)) continue;
    const section = loaded?.sections?.[descriptor.key];
    sections[descriptor.key] = {
      custom: section?.custom ?? [],
      title: section?.title ?? '',
      visible: section?.visible ?? true,
      fields: Object.fromEntries(
        descriptor.fields.map((item) => [
          item.key,
          section?.fields[item.key] ?? { value: '', visible: true },
        ]),
      ),
      groups: Object.fromEntries(
        descriptor.groups.map((item) => [
          item.key,
          section?.groups[item.key] ?? [],
        ]),
      ),
    };
  }
  const custom = loaded?.custom_sections ?? [];
  return {
    sections,
    custom_sections: custom,
    basic_hidden: loaded?.basic_hidden ?? [],
    removed_sections: [...removed],
    order: [
      ...new Set([
        ...(loaded?.order ?? []),
        ...shape.sections
          .filter((item) => item.key !== 'summary')
          .map((item) => item.key),
        ...custom.map((item) => item.id),
      ]),
    ].filter((key) => key !== 'summary' && !removed.has(key)),
  };
}

watch(resources.data, (value) => {
  if (!value || !target.value) return;
  const loaded = value.loaded;
  version.value = loaded?.version ?? 0;
  batch.value = loaded && 'batch' in loaded ? loaded.batch : undefined;
  if (loaded && 'model' in loaded) {
    loadModelContent(loaded);
  }
  template.value = loaded && 'name' in loaded ? loaded : undefined;
  templateName.value = template.value?.name ?? '';
  templateDescription.value = template.value?.description ?? '';
  form.value = {
    attachments: loaded?.attachments ?? [],
    basic_info: loaded?.basic_info ?? {},
    content: completeContent(value.layout, loaded?.content),
    locale: loaded?.locale ?? 'en',
  };
  if (!visibleNav.value.some((item) => item.key === selectedSection.value)) {
    selectedSection.value = templateMode.value
      ? preferredTemplateSection()
      : (form.value.content.order[0] ?? 'summary');
  }
  baseline.value = signature.value;
  reset();
});

watch(
  [target, previewSignature, previewRefresh, previewModelIdentity, model],
  ([record], _previous, onCleanup) => {
    const input = payload.value;
    if (!record || !input) return;
    const controller = new AbortController();
    previewLoading.value = true;
    previewError.value = '';
    const timer = setTimeout(async () => {
      try {
        const result = await (record.mode === 'model'
          ? contentApi.previewModel(
              record.brandId,
              record.id,
              {
                ...input,
                ...(previewModelIdentity.value
                  ? { model_identity: previewModelIdentity.value }
                  : {}),
              },
              controller.signal,
            )
          : contentApi.preview(
              record.brandId,
              record.mode === 'batch' ? record.id : undefined,
              input,
              controller.signal,
            ));
        if (!controller.signal.aborted) {
          scrollTop = frame.value?.contentDocument?.defaultView?.scrollY ?? 0;
          html.value = result.html;
        }
      } catch (reason) {
        if (!controller.signal.aborted)
          previewError.value = getApiMessage(
            reason,
            $t('content-editor.previewFailed'),
          );
      } finally {
        if (!controller.signal.aborted) previewLoading.value = false;
      }
    }, 280);
    onCleanup(() => {
      clearTimeout(timer);
      controller.abort();
    });
  },
);

function confirmDiscard(): Promise<boolean> {
  return new Promise((resolve) =>
    Modal.confirm({
      centered: true,
      title: $t('content-editor.discardTitle'),
      okText: $t('dialog-dismiss.discard'),
      cancelText: $t('dialog-dismiss.keepEditing'),
      okButtonProps: { danger: true, icon: h(Trash2, { class: 'size-4' }) },
      cancelButtonProps: { icon: h(SquarePen, { class: 'size-4' }) },
      maskClosable: true,
      zIndex: 1200,
      onOk: () => resolve(true),
      onCancel: () => resolve(false),
    }),
  );
}

async function closeWithoutDiscard() {
  bypassDiscard = true;
  await api.close();
}

function clear() {
  closeSectionConfirmation();
  target.value = undefined;
  batch.value = undefined;
  model.value = undefined;
  modelNames.value = undefined;
  initialModelIdentity.value = undefined;
  hasSavedModelContent.value = false;
  template.value = undefined;
  form.value = undefined;
  version.value = 0;
  baseline.value = '';
  html.value = '';
  previewError.value = '';
  previewLoading.value = false;
  scrollTop = 0;
  reset();
}

function open(record: Target, opener?: HTMLElement) {
  clear();
  trigger = props.embedded
    ? undefined
    : (opener ??
      (document.activeElement instanceof HTMLElement
        ? document.activeElement
        : undefined));
  target.value = { ...record };
  activeTemplateTab.value = 'identification';
  selectedSection.value = 'basic';
  bypassDiscard = false;
  launchingPreview = false;
  if (!props.embedded) api.open();
}

function updateModel(current: ModelContentDraft['model']) {
  if (
    target.value?.mode === 'model' &&
    target.value.id === current.id &&
    current.version >= (model.value?.version ?? 0)
  ) {
    model.value = current;
  }
}

function loadModelContent(draft: ModelContentDraft) {
  const { brand_model, factory_model, version } = draft.model;
  updateModel(draft.model);
  modelNames.value = { brand_model, factory_model };
  initialModelIdentity.value = { brand_model, factory_model, version };
  hasSavedModelContent.value = draft.has_saved_content;
}

function preferredTemplateSection() {
  return (
    visibleNav.value.find(({ key, number }) => number && sectionTab.has(key))
      ?.key ??
    visibleNav.value[0]?.key ??
    ''
  );
}

function selectTemplateTab(key: string | number) {
  const tab = templateTabs.find((item) => item.key === key);
  if (!tab || tab.key === activeTemplateTab.value) return;
  activeTemplateTab.value = tab.key;
  selectedSection.value = preferredTemplateSection();
}

function moveSection(offset: number, event: MouseEvent) {
  const order = form.value?.content.order;
  if (!order || editorDisabled.value) return;
  const from = order.indexOf(selectedSection.value);
  const to = from + offset;
  if (from < 0 || to < 0 || to >= order.length) return;
  const [key] = order.splice(from, 1);
  if (key) order.splice(to, 0, key);
  const button = event.currentTarget;
  if (
    button instanceof HTMLButtonElement &&
    button === document.activeElement
  ) {
    void nextTick(() => {
      if (button.isConnected && document.activeElement === document.body) {
        button.focus({ preventScroll: true });
      }
    });
  }
}

function addSection() {
  const content = form.value?.content;
  if (!content || content.custom_sections.length >= 20) return;
  const id = crypto.randomUUID();
  content.custom_sections.push({ fields: [], id, title: '', visible: true });
  content.order.push(id);
  selectedSection.value = id;
}

function closeSectionConfirmation() {
  sectionConfirmation?.destroy();
  sectionConfirmation = undefined;
}

function confirmSectionRemoval(key: string) {
  const content = form.value?.content;
  if (
    !content?.order.includes(key) ||
    editorDisabled.value ||
    sectionConfirmation
  )
    return;
  const confirmation = Modal.confirm({
    centered: true,
    title: $t('content-editor.removeSectionPrompt'),
    okText: $t('content-editor.confirmRemoveSection'),
    cancelText: $t('catalog.cancel'),
    okButtonProps: { danger: true },
    maskClosable: true,
    zIndex: token.value.zIndexPopupBase + 100,
    afterClose() {
      if (sectionConfirmation === confirmation) sectionConfirmation = undefined;
    },
    onOk() {
      const current = form.value;
      if (current?.content !== content || editorDisabled.value) return;
      const position = content.order.indexOf(key);
      if (position === -1) return;
      const navPosition = visibleNav.value.findIndex(
        (item) => item.key === key,
      );
      if (layout.value?.sections.some((item) => item.key === key)) {
        content.removed_sections = [...(content.removed_sections ?? []), key];
        delete content.sections[key];
        const role = contentAttachmentRole[key];
        if (role) {
          current.attachments = current.attachments.filter(
            (item) => !belongsToContentRole(item, role),
          );
        }
      } else {
        content.custom_sections = content.custom_sections.filter(
          (item) => item.id !== key,
        );
      }
      content.order.splice(position, 1);
      if (
        selectedSection.value === key &&
        !(target.value?.mode === 'model' && key === 'basic')
      ) {
        selectedSection.value = templateMode.value
          ? (visibleNav.value[navPosition]?.key ??
            visibleNav.value[navPosition - 1]?.key ??
            '')
          : (content.order[position] ??
            content.order[position - 1] ??
            'summary');
      }
    },
  });
  sectionConfirmation = confirmation;
}

async function loadLatest(force = false) {
  if (force) {
    form.value = undefined;
    html.value = '';
  }
  if (force || !changed.value || (await confirmDiscard())) resources.reload();
}

async function save() {
  const record = target.value;
  const input = payload.value;
  if (!record || !input || editorDisabled.value) return;
  const changedIdentity = modelIdentityChange.value;
  if (
    changedIdentity &&
    (!changedIdentity.brand_model || !changedIdentity.factory_model)
  ) {
    selectedSection.value = 'basic';
    error.value = $t('content-editor.requiredModelNames');
    return;
  }
  if (record.mode === 'template' && !templateName.value.trim()) {
    error.value = $t('content-editor.requiredName');
    return;
  }
  if (
    input.content.custom_sections.some((item) => !item.title.trim()) ||
    [
      ...Object.values(input.content.sections).flatMap((item) => item.custom),
      ...input.content.custom_sections.flatMap((item) => item.fields),
    ].some((item) => item.value.trim() && !item.label.trim())
  ) {
    error.value = $t('content-editor.requiredSection');
    return;
  }
  await persist(
    async () => {
      if (record.mode === 'batch') {
        const result = await contentApi.saveBatch(
          record.brandId,
          record.id,
          version.value,
          input,
        );
        version.value = result.version;
        batch.value = result.batch;
      } else if (record.mode === 'model') {
        const result = await contentApi.saveModel(
          record.brandId,
          record.id,
          version.value,
          {
            ...input,
            ...(changedIdentity && {
              model_identity: changedIdentity,
              save_content: contentChanged.value,
            }),
          },
        );
        version.value = result.version;
        loadModelContent(result);
      } else {
        const templateInput = {
          ...input,
          name: templateName.value.trim(),
          description: templateDescription.value.trim(),
        };
        const result: TemplateDraft = await contentApi.saveTemplate(
          record.brandId,
          templateInput,
          idempotencyKey(templateInput),
          template.value,
        );
        version.value = result.version;
        template.value = result;
      }
    },
    () => {
      baseline.value = signature.value;
      emit('saved');
      if (launchingPreview) void goToPublication();
    },
  );
}

async function goToPublication() {
  const record = target.value;
  if (!record || record.mode !== 'batch' || !record.id) return;
  if (changed.value) {
    launchingPreview = true;
    await save();
    launchingPreview = false;
    return;
  }
  bypassDiscard = true;
  api.close();
  await router.push({
    name: 'CatalogBatchPublicationPreview',
    params: { brandKey: record.brandCode, batchId: record.id },
  });
}

defineExpose({
  busy: saving,
  changed,
  clear,
  confirmDiscard,
  open,
  reload: loadLatest,
  updateModel,
});
</script>

<template>
  <component
    :is="embedded ? 'section' : Drawer"
    :class="
      embedded ? 'content-editor-embedded' : 'w-[min(1570px,100vw)] max-w-full'
    "
    v-bind="
      embedded
        ? {}
        : {
            placement: 'right',
            closeIconPlacement: 'right',
            contentClass: '!overflow-hidden !p-0',
            zIndex: 1000,
            confirmText: $t('catalog.saveDraft'),
            showConfirmButton: !editorDisabled && !!form,
            submitting: saving,
            title: $t(
              target?.mode === 'batch'
                ? 'content-editor.batchEdit'
                : template
                  ? 'content-editor.editTemplate'
                  : 'content-editor.newTemplate',
            ),
          }
    "
  >
    <div v-if="resources.error.value && !form" class="p-5">
      <Alert :message="resources.error.value" type="error" show-icon
        ><template #action
          ><Button size="small" @click="resources.reload()"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          ></template
        ></Alert
      >
    </div>
    <Skeleton v-else-if="!form || !layout || !target" class="p-6" active />
    <div
      v-else
      class="content-workspace h-full min-h-0"
      :class="{ 'rounded-lg border border-border': embedded }"
    >
      <div class="content-edit-area min-w-0 overflow-auto">
        <div
          class="content-edit-header grid gap-3 border-b border-border px-5 py-4"
        >
          <div class="flex flex-wrap items-center gap-2">
            <strong>{{ target.brandName }}</strong>
            <template v-if="batch"
              ><span>{{ batch.brand_model }} / {{ batch.color_name }}</span
              ><Tag
                >{{ batch.batch_code }} · {{ batch.manufacture_month }}</Tag
              ></template
            >
            <span v-else-if="model">{{ model.brand_model }}</span>
            <Tag v-if="version">{{
              $t('content-editor.sourceVersion', { version })
            }}</Tag>
            <Tag v-if="source" color="blue">{{ source }}</Tag>
            <Tag v-if="changed" color="orange">{{
              $t('content-editor.unsaved')
            }}</Tag>
          </div>
          <slot
            v-if="target.mode === 'model'"
            name="model-source"
            :has-saved-content="hasSavedModelContent"
          ></slot>
          <Form
            v-if="target.mode === 'template'"
            class="grid gap-3 sm:grid-cols-[1fr_1.4fr]"
            layout="vertical"
          >
            <FormItem
              :html-for="`${templateFieldsId}-name`"
              :label="$t('content-editor.templateName')"
              class="!mb-0"
              required
            >
              <Input
                :id="`${templateFieldsId}-name`"
                v-model:value="templateName"
                :disabled="editorDisabled"
                :maxlength="120"
                aria-required="true"
              />
            </FormItem>
            <FormItem
              :html-for="`${templateFieldsId}-description`"
              :label="$t('content-editor.templateDescription')"
              class="!mb-0"
            >
              <Input
                :id="`${templateFieldsId}-description`"
                v-model:value="templateDescription"
                :disabled="editorDisabled"
                :maxlength="500"
              />
            </FormItem>
          </Form>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
            <label class="flex items-center gap-3">
              {{ $t('content-editor.sourceLanguage') }}
              <Select
                v-model:value="form.locale"
                :aria-label="$t('content-editor.sourceLanguage')"
                :disabled="editorDisabled"
                :options="contentLanguageOptions"
                :virtual="false"
                class="w-56"
                option-filter-prop="label"
                show-search
              />
            </label>
            <span class="text-xs text-muted-foreground">{{
              $t('content-editor.sourceLanguageAvailability')
            }}</span>
          </div>
        </div>
        <Alert
          v-if="error || stale || readOnly"
          class="mx-5 mt-4"
          show-icon
          :type="error || stale ? 'warning' : 'info'"
          :message="
            stale
              ? $t('content-editor.conflict')
              : error || $t('content-editor.readOnly')
          "
        >
          <template v-if="stale" #action
            ><Button size="small" @click="loadLatest()"
              ><template #icon
                ><RotateCw aria-hidden="true" class="size-4" /></template
              >{{ $t('content-editor.reloadDraft') }}</Button
            ></template
          >
        </Alert>
        <component
          :is="templateMode ? Tabs : 'div'"
          v-bind="
            templateMode
              ? {
                  activeKey: activeTemplateTab,
                  destroyInactiveTabPane: true,
                  onChange: selectTemplateTab,
                  class: 'content-template-tabs',
                }
              : {}
          "
        >
          <component
            v-for="tab in templateMode ? templateTabs : ungroupedTabs"
            :is="templateMode ? TabPane : 'div'"
            :key="tab.key"
            :tab="templateMode ? $t(tab.label) : undefined"
          >
            <p
              v-if="templateMode"
              class="mb-0 px-5 pt-3 text-xs text-muted-foreground"
            >
              {{ $t('content-editor.templateTabOrder') }}
            </p>
            <div class="content-fields-layout grid items-start gap-4 p-5">
              <nav
                class="content-navigation grid gap-1"
                :aria-label="$t('content-editor.sectionNavigation')"
              >
                <div
                  v-for="item in visibleNav"
                  :key="item.key"
                  class="content-navigation-item relative min-w-0 max-w-full rounded-md"
                  :class="{
                    'content-navigation-item-sortable':
                      item.number &&
                      selectedSection === item.key &&
                      !editorDisabled,
                    'bg-primary/10': selectedSection === item.key,
                    'hover:bg-muted': selectedSection !== item.key,
                  }"
                >
                  <button
                    type="button"
                    :aria-current="
                      selectedSection === item.key ? 'true' : undefined
                    "
                    class="content-navigation-label flex w-full items-baseline gap-2 rounded-md px-3 py-2 text-left text-sm"
                    :class="{
                      'font-semibold text-primary':
                        selectedSection === item.key,
                    }"
                    @click="selectedSection = item.key"
                  >
                    <span
                      v-if="item.number"
                      class="w-5 shrink-0 tabular-nums"
                      >{{ item.number }}</span
                    >
                    <span class="min-w-0 break-words">
                      {{ item.label }}
                      <span
                        v-if="item.visible === false"
                        class="ml-1 text-xs text-muted-foreground"
                        >{{ $t('content-editor.hidden') }}</span
                      >
                    </span>
                  </button>
                  <div
                    v-if="
                      selectedSection === item.key &&
                      item.number &&
                      !editorDisabled
                    "
                    class="absolute end-1.5 top-1/2 flex -translate-y-1/2 gap-0.5"
                  >
                    <Tooltip
                      v-for="action in sectionMoveActions"
                      :key="action.offset"
                      :title="action.label"
                      :trigger="['hover', 'focus']"
                    >
                      <button
                        type="button"
                        :aria-label="action.label"
                        :aria-disabled="action.disabled || undefined"
                        class="inline-flex size-6 items-center justify-center rounded text-primary focus-visible:outline-2 focus-visible:outline-primary"
                        :class="
                          action.disabled
                            ? 'cursor-not-allowed opacity-45'
                            : 'hover:bg-primary/15'
                        "
                        @click="moveSection(action.offset, $event)"
                      >
                        <component
                          :is="action.icon"
                          aria-hidden="true"
                          class="size-4"
                        />
                      </button>
                    </Tooltip>
                    <Tooltip
                      :title="$t('content-editor.removeSection')"
                      :trigger="['hover', 'focus']"
                    >
                      <button
                        type="button"
                        :aria-label="$t('content-editor.removeSection')"
                        class="inline-flex size-6 items-center justify-center rounded text-destructive hover:bg-destructive/10 focus-visible:outline-2 focus-visible:outline-destructive"
                        @click="confirmSectionRemoval(item.key)"
                      >
                        <SquareMinus aria-hidden="true" class="size-4" />
                      </button>
                    </Tooltip>
                  </div>
                </div>
                <Button
                  v-if="!editorDisabled"
                  size="small"
                  class="mt-2"
                  :disabled="form.content.custom_sections.length >= 20"
                  @click="addSection"
                  ><template #icon
                    ><Plus aria-hidden="true" class="size-4" /></template
                  >{{ $t('content-editor.addSection') }}</Button
                >
              </nav>
              <div v-if="selectedSection" class="min-w-0 space-y-3">
                <ModelIdentificationFields
                  v-if="model && modelNames && selectedSection === 'basic'"
                  v-model:names="modelNames"
                  v-model:hidden="form.content.basic_hidden"
                  :brand-name="
                    resources.data.value?.publicBrandName ?? target.brandCode
                  "
                  :disabled="editorDisabled"
                  :model="model"
                />
                <ContentSectionForm
                  v-model="form.content"
                  v-model:attachments="form.attachments"
                  :active="selectedSection"
                  :basic="form.basic_info"
                  :brand-id="target.brandId"
                  :brand-name="target.brandName"
                  :disabled="editorDisabled"
                  :grouped="templateMode"
                  :identity="editorIdentity"
                  :layout="layout"
                />
              </div>
              <p v-else class="m-0 text-sm text-muted-foreground">
                {{ $t('content-editor.emptyTemplateTab') }}
              </p>
            </div>
          </component>
        </component>
      </div>
      <aside
        class="content-preview flex min-h-0 min-w-0 flex-col border-l border-border bg-muted/45"
      >
        <div
          class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-4 py-3"
        >
          <div class="inline-flex flex-wrap items-center gap-3">
            <strong>{{ $t('content-editor.preview') }}</strong>
            <Tag color="blue">{{ $t('content-editor.previewDraft') }}</Tag>
          </div>
          <Space>
            <Button
              size="small"
              :type="mode === 'mobile' ? 'primary' : 'default'"
              @click="mode = 'mobile'"
              ><template #icon
                ><Smartphone aria-hidden="true" class="size-4" /></template
              >{{ $t('content-editor.mobile') }}</Button
            >
            <Button
              size="small"
              :type="mode === 'desktop' ? 'primary' : 'default'"
              @click="mode = 'desktop'"
              ><template #icon
                ><Monitor aria-hidden="true" class="size-4" /></template
              >{{ $t('content-editor.desktop') }}</Button
            >
          </Space>
        </div>
        <Alert
          v-if="previewError"
          :message="previewError"
          type="warning"
          show-icon
          class="m-3"
          ><template #action
            ><Button size="small" @click="previewRefresh++"
              ><template #icon
                ><RotateCw aria-hidden="true" class="size-4" /></template
              >{{ $t('content-editor.previewRetry') }}</Button
            ></template
          ></Alert
        >
        <p
          v-else-if="previewLoading"
          class="px-4 py-1 text-xs text-muted-foreground"
          role="status"
        >
          {{ $t('content-editor.previewPending') }}
        </p>
        <div
          ref="previewContainer"
          class="relative m-3 min-h-[250px] flex-1 overflow-hidden rounded-lg border border-border bg-card"
        >
          <iframe
            v-if="html"
            ref="frame"
            :srcdoc="html"
            :title="$t('content-editor.previewDraft')"
            sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-downloads"
            class="absolute block origin-top-left border-0"
            :style="{
              width: `${viewport}px`,
              height: `${(height || 620) / scale}px`,
              left: `${Math.max(0, (width - viewport * scale) / 2)}px`,
              transform: `scale(${scale})`,
            }"
            @load="frame?.contentDocument?.defaultView?.scrollTo(0, scrollTop)"
          />
          <Skeleton
            v-else-if="!previewError"
            :aria-label="$t('content-editor.previewSkeleton')"
            class="p-6"
            active
          />
        </div>
      </aside>
    </div>
    <div v-if="embedded && form && !readOnly" class="flex justify-end pt-3">
      <Button
        :disabled="editorDisabled || !changed"
        :loading="saving"
        type="primary"
        @click="save"
      >
        <template #icon><Save aria-hidden="true" class="size-4" /></template>
        {{ $t('catalog.saveDraft') }}
      </Button>
    </div>
    <template #prepend-footer>
      <Button
        v-if="batch"
        :disabled="saving || (changed && editorDisabled)"
        @click="goToPublication"
        ><template #icon><Eye aria-hidden="true" class="size-4" /></template
        >{{ $t('publication.preview') }}</Button
      >
    </template>
    <template #confirmIcon><Save aria-hidden="true" class="size-4" /></template>
  </component>
</template>

<style scoped>
.content-editor-embedded {
  container-type: inline-size;
}
.content-editor-embedded .content-workspace {
  height: max(32rem, 100dvh - 20rem);
  overflow: hidden;
}
.content-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(355px, 35%);
}
.content-template-tabs :deep(.ant-tabs-nav) {
  margin-bottom: 0;
  padding-inline: 1.25rem;
}
.content-fields-layout {
  grid-template-columns: minmax(178px, 213px) minmax(0, 1fr);
}
.content-navigation {
  position: sticky;
  top: 1rem;
}
.content-navigation-item-sortable .content-navigation-label {
  padding-inline-end: 5.5rem;
}
@container (max-width: 1050px) {
  .content-editor-embedded .content-fields-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .content-editor-embedded .content-navigation {
    position: static;
    display: flex;
    flex-wrap: wrap;
  }
  .content-editor-embedded .content-workspace {
    grid-template-columns: minmax(0, 1fr) minmax(265px, 38%);
  }
}
@container (max-width: 720px) {
  .content-editor-embedded .content-workspace {
    height: auto;
    grid-template-columns: minmax(0, 1fr);
  }
  .content-editor-embedded .content-edit-area {
    overflow: visible;
  }
  .content-editor-embedded .content-preview {
    min-height: 580px;
  }
}
@media (max-width: 1050px) {
  .content-fields-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .content-navigation {
    position: static;
    display: flex;
    flex-wrap: wrap;
  }
  .content-workspace {
    grid-template-columns: minmax(0, 1fr) 320px;
  }
}
@media (max-width: 760px) {
  .content-workspace {
    grid-template-columns: minmax(0, 1fr);
    overflow: auto;
  }
  .content-edit-area {
    overflow: visible;
  }
  .content-preview {
    min-height: 580px;
  }
}
</style>
