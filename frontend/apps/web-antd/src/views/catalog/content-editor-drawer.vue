<script lang="ts" setup>
import type {
  ScanPageLayout,
  ScanPageTitles,
} from '#/api/core/brand-page-template';
import type { BatchAttachment } from '#/api/core/files';
import type { ScanTranslations } from '#/api/core/scan-translations';
import type {
  MissingScanField,
  ModelQrContentInput,
  ModelQrImportPreview,
} from '#/api/core/model-qr';
import type {
  BatchContentDraft,
  ContentInput,
  ContentLayout,
  Labelled,
  ModelContentDraft,
  ModelContentInput,
  ModelNames,
  ProductContent,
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
  Checkbox,
  Form,
  FormItem,
  Modal,
  Segmented,
  Select,
  Skeleton,
  Space,
  TabPane,
  Tabs,
  Tag,
  theme,
  Tooltip,
} from 'ant-design-vue';

import { getBrandOptionApi } from '#/api/core/brands';
import { modelQrApi } from '#/api/core/model-qr';
import {
  contentApi,
  contentImageSlots,
  hasCustomFieldValue,
} from '#/api/core/product-content';
import { getApiErrorCode, getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { describeDraftSource } from './catalog-choices';
import { useCatalogEditor } from './catalog-editor-state';
import { useCatalogLoad } from './catalog-state';
import {
  belongsToContentRole,
  contentAttachmentRole,
} from './content-attachment-role';
import {
  contentLanguageOptions,
  scanPreviewLanguageOptions,
} from './content-languages';
import ContentSectionForm from './content-section-form.vue';
import { contentIssue } from './content-validation';
import { complianceKeys, documentTitle, groupedSectionKeys } from './compliance-section';
import ModelIdentificationFields from './model-identification-fields.vue';
import {
  effectiveQrLayout,
  mergeBatchLayout,
  updateBatchLayout,
  updateQrLayout,
} from './qr-page-arrangement';
import ScanContentExchange from './scan-content-exchange.vue';
import ScanEditorSwitch from './scan-editor-switch.vue';
import ScanPageLayoutFields from './scan-page-layout-fields.vue';
import { scanPageSections } from './scan-page-layout-options';
import ScanPageTitleFields from './scan-page-title-fields.vue';
import { availableLanguages, translatedSectionView } from './scan-language-view';
import ScanTranslationPanel from './scan-translation-panel.vue';

interface TargetBrand {
  brandCode: string;
  brandId: string;
  brandName: string;
  readonly?: boolean;
}

type Target = TargetBrand &
  (
    | { id: string; mode: 'batch' | 'model' }
    | { id: string; mode: 'qr'; modelId: string; modelName: string }
  );

const props = defineProps<{
  embedded?: boolean;
  qrBusy?: boolean;
  qrReviewPending?: boolean;
  qrReadonly?: boolean;
}>();
const emit = defineEmits<{ saved: []; translationsChanged: [] }>();
const router = useRouter();
const { locale } = useI18n();
const { token } = theme.useToken();
const target = shallowRef<Target>();
const selectedSection = ref('basic');
const qrTab = ref('content');
const qrSettingsPanel = ref<'content' | 'layout'>('content');
const translations = shallowRef<ScanTranslations>();
const qrSectionSelectId = useId();
const translationArea = useTemplateRef<HTMLElement>('translationArea');
const pageLayout = ref<ScanPageLayout>({});
const qrTitles = ref<ScanPageTitles>({});
const inheritedLayout = ref<ScanPageLayout>({});
const previewInheritedLayout = ref<ScanPageLayout>();
const canAdoptLayout = ref(false);
const adoptLayout = ref(false);
const form = ref<
  Omit<ContentInput, 'attachments'> & { attachments: BatchAttachment[] }
>();
const batch = shallowRef<BatchContentDraft['batch']>();
const model = shallowRef<ModelContentDraft['model']>();
const modelNames = ref<ModelNames>();
const initialModelIdentity = shallowRef<ModelContentInput['model_identity']>();
const hasSavedModelContent = ref(false);
const version = ref(0);
const baseline = ref('');
const mode = ref<'desktop' | 'mobile'>('mobile');
const html = ref('');
const previewError = ref('');
const previewLoading = ref(false);
const previewRefresh = ref(0);
const previewLocale = ref<string>();
const previewLocales = computed(() => availableLanguages(translations.value));
const previewContainer = useTemplateRef('previewContainer');
const workspace = useTemplateRef('workspace');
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

const { error, persist, reset, saving, stale } =
  useCatalogEditor();
function getDraft(record: Target, signal: AbortSignal) {
    if (record.mode === 'qr') {
      return modelQrApi
        .content(record.brandId, record.modelId, record.id, signal)
        .then((draft) => ({ draft, mode: 'qr' as const }));
    }
    const { brandId, id, mode } = record;
    if (mode === 'batch')
      return contentApi.batch(brandId, id, signal).then((draft) => ({ draft, mode }));
    return contentApi.model(brandId, id, signal).then((draft) => ({ draft, mode }));
}
const resources = useCatalogLoad(target, async (record, signal) => {
  const [layout, loaded, profile] = await Promise.all([
    contentApi.layout(signal),
    getDraft(record, signal),
    record.mode === 'model'
      ? getBrandOptionApi(record.brandId, signal)
      : undefined,
  ]);
  return {
    layout,
    loaded,
    publicBrandName: profile?.public_name || record.brandCode,
  };
});
const layout = computed(() => resources.data.value?.layout);
const isQrEditor = computed(() => target.value?.mode === 'qr');
const contentLocale = computed(() =>
  isQrEditor.value ? previewLocale.value ?? form.value?.locale ?? 'en' : locale.value,
);
const hasLayoutTab = computed(() => !isQrEditor.value);
const currentInheritedLayout = computed(() =>
  adoptLayout.value
    ? (previewInheritedLayout.value ?? inheritedLayout.value)
    : inheritedLayout.value,
);
const layoutSections = computed(() =>
  scanPageSections(
    translatedView.value?.schema ?? layout.value,
    contentLocale.value,
    translatedView.value?.draft ?? form.value,
    target.value?.mode === 'qr' ? 'qr' : undefined,
  ),
);
const currentPageLayout = computed(() => {
  if (!form.value) return {};
  if (target.value?.mode === 'batch') {
    return effectiveQrLayout(
      form.value,
      mergeBatchLayout(currentInheritedLayout.value, pageLayout.value),
      true,
    );
  }
  return effectiveQrLayout(form.value, pageLayout.value);
});
const titleOverrides = computed<ScanPageTitles>({
  get: () => {
    if (target.value?.mode !== 'qr') return pickTitles(pageLayout.value);
    const units = translatedUnits.value;
    return units ? {
      h1: units['layout.h1'] ?? qrTitles.value.h1,
      title: units['layout.title'] ?? qrTitles.value.title,
    } : qrTitles.value;
  },
  set: (next) => {
    if (translatedView.value) return;
    if (target.value?.mode === 'qr') qrTitles.value = next;
    else
      pageLayout.value = {
        ...pageLayout.value,
        h1: next.h1,
        title: next.title,
      };
  },
});
const payload = computed<ModelQrContentInput | undefined>(() => {
  if (!form.value) return undefined;
  const { attachments, ...data } = form.value;
  return {
    ...data,
    layout: pageLayout.value,
    ...(target.value?.mode === 'qr' && { title_overrides: qrTitles.value }),
    ...(target.value?.mode === 'batch' &&
      adoptLayout.value && {
        inherit_current_layout: true,
      }),
    attachments: attachments.map(
      ({
        description,
        display_name,
        external_url,
        file_version_id,
        grant_id,
        role,
        slot_key,
        visible,
      }) => ({
        description,
        display_name: display_name.trim(),
        ...(external_url ? { external_url } : { file_version_id, grant_id }),
        ...(role ? { role } : {}),
        slot_key,
        visible,
      }),
    ),
  };
});
const signature = computed(() => JSON.stringify(payload.value));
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
const { allows } = useStaffPermissions();
const canEditContent = computed(() => {
  const record = target.value;
  if (!record) return false;
  if (record.mode === 'model') return allows('model.content.edit');
  if (record.mode === 'batch') return allows('batch.content.edit');
  return allows('model.qr.edit');
});
const canEditIdentity = computed(
  () => target.value?.mode === 'model' && allows('model.edit'),
);
const canEditAttachments = computed(
  () => target.value?.mode !== 'batch' || allows('batch.attachments.edit'),
);
const changed = computed(() =>
  Boolean(form.value && (contentChanged.value || modelIdentityChange.value)),
);
const readOnly = computed(() =>
  Boolean(
    target.value?.readonly ||
    (target.value?.mode === 'qr' && props.qrReadonly) ||
    model.value?.status === 'archived' ||
    (!canEditContent.value && !canEditIdentity.value),
  ),
);
const editorDisabled = computed(() =>
  Boolean(readOnly.value || saving.value || stale.value || props.qrBusy),
);
const contentDisabled = computed(
  () => editorDisabled.value || !canEditContent.value || !!translatedView.value,
);
const qrActionsBlocked = computed(
  () => changed.value || saving.value || stale.value || resources.loading.value,
);
const translationTarget = computed(() => {
  const record = target.value;
  return record?.mode === 'qr'
    ? { brandId: record.brandId, modelId: record.modelId, qrId: record.id }
    : undefined;
});
const translatedUnits = computed(() => previewLocale.value
  ? translations.value?.units[previewLocale.value] : undefined);
const translatedView = computed(() => translatedUnits.value && form.value && layout.value
  ? translatedSectionView(form.value, layout.value, translatedUnits.value) : undefined);
const hasTranslations = computed(() => previewLocales.value.length > 1);
const outdatedPreview = computed(() => translations.value?.languages.some(
  (row) => row.locale === previewLocale.value && row.status === 'stale',
));
const displayUnits = computed(() => translatedUnits.value ?? (
  form.value?.locale === translations.value?.source_locale ? translations.value?.source_units : undefined
));
const sourceLanguageOptions = computed(() => contentLanguageOptions.map((item) => ({
  ...item,
  disabled: !item.value || item.value !== form.value?.locale && (hasTranslations.value
    ? changed.value || !previewLocales.value.includes(item.value)
    : item.disabled),
})));
function selectLanguage(value?: string) {
  if (!form.value) return;
  if (!value || value === form.value.locale) {
    previewLocale.value = undefined;
  } else if (hasTranslations.value && previewLocales.value.includes(value) && !changed.value) {
    previewLocale.value = value;
  } else if (!hasTranslations.value && !editorDisabled.value && ['zh-CN', 'en'].includes(value)) {
    form.value.locale = value;
  }
}
watch(previewLocales, (locales) => {
  if (previewLocale.value && !locales.includes(previewLocale.value)) previewLocale.value = undefined;
});
const previewLanguageOptions = computed(() =>
  scanPreviewLanguageOptions(previewLocales.value),
);
watch(changed, (dirty) => {
  if (dirty) previewLocale.value = undefined;
});
const previewModelIdentity = computed<ModelNames | undefined>(() => {
  const initial = initialModelIdentity.value;
  const edited = modelIdentityChange.value;
  if (!initial || !edited) return undefined;
  return {
    brand_model: edited.brand_model || initial.brand_model,
    factory_model: edited.factory_model,
  };
});
const source = computed(() =>
  batch.value?.source ? describeDraftSource(batch.value.source) : '',
);
const editorIdentity = computed((): Record<string, string> | undefined => {
  const record = batch.value;
  if (!record) return undefined;
  return {
    batch_code: record.batch_code ?? '',
    color: record.color_names?.join(' / ') || record.color_name || '',
    manufacture_month: record.manufacture_month ?? '',
    brand_name: target.value?.brandName ?? '',
    factory_model: record.factory_model,
    model: record.brand_model,
  };
});
const nav = computed(() => {
  const draft = translatedView.value?.draft.content ?? form.value?.content;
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
  const order = isQrEditor.value ? groupedSectionKeys(draft.order) : draft.order;
  const entries = ['summary', ...order].flatMap((key, position) => {
    const item = labels.get(key);
    if (item && isQrEditor.value && complianceKeys.includes(key)) {
      item.label = documentTitle(draft.sections[key]?.title, contentLocale.value);
      item.visible = complianceKeys.some((id) => draft.sections[id]?.visible);
    }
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
const qrSectionOptions = computed(() =>
  nav.value.map(({ key, label, number, visible }) => ({
    label: [
      number && `${number} ·`,
      label,
      visible === false && `(${$t('content-editor.hidden')})`,
    ]
      .filter(Boolean)
      .join(' '),
    value: key,
  })),
);
const selectedQrSection = computed(() =>
  nav.value.find(({ key }) => key === selectedSection.value),
);
const editingSections = computed(() =>
  isQrEditor.value && complianceKeys.includes(selectedSection.value)
    ? complianceKeys.filter((key) => form.value?.content.sections[key])
    : [selectedSection.value],
);

function setQrSettingsPanel(panel: 'content' | 'layout') {
  qrSettingsPanel.value = panel;
  qrTab.value = panel;
}

const dismissOutside = useDialogDismiss({
  isDirty: () => changed.value,
  isBusy: () => saving.value || !!props.qrBusy,
  close: closeWithoutDiscard,
});

const [Drawer, api] = useVbenDrawer({
  onBeforeClose() {
    if (saving.value || props.qrBusy) return false;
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
  return contentLocale.value === 'zh-CN' ? item.zh : item.en;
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
    ...(loaded?.basic_measurements && {
      basic_measurements: loaded.basic_measurements,
    }),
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
  const draft = loaded?.draft;
  version.value = draft?.version ?? 0;
  if (loaded) loadPageLayout(loaded.draft);
  batch.value = loaded?.mode === 'batch' ? loaded.draft.batch : undefined;
  if (loaded?.mode === 'model') {
    loadModelContent(loaded.draft);
  }
  form.value = {
    attachments: draft?.attachments ?? [],
    basic_info: draft?.basic_info ?? {},
    content: completeContent(value.layout, draft?.content),
    locale: draft?.locale ?? 'en',
  };
  if (!nav.value.some((item) => item.key === selectedSection.value)) {
    selectedSection.value = form.value.content.order[0] ?? 'summary';
  }
  baseline.value = signature.value;
  reset();
});

watch(
  [
    target,
    signature,
    previewRefresh,
    previewModelIdentity,
    model,
    () => props.qrReviewPending,
    previewLocale,
  ],
  ([record], _previous, onCleanup) => {
    const input = payload.value;
    if (!record || !input) return;
    const controller = new AbortController();
    previewLoading.value = true;
    previewError.value = '';
    const timer = setTimeout(async () => {
      try {
        let result: { html: string; inherited_layout?: ScanPageLayout };
        if (record.mode === 'qr') {
          result = props.qrReviewPending
            ? await modelQrApi.savedPreview(
                record.brandId,
                record.modelId,
                record.id,
                controller.signal,
                previewLocale.value,
              )
            : await modelQrApi.preview(
                record.brandId,
                record.modelId,
                record.id,
                input,
                controller.signal,
                previewLocale.value,
              );
        } else if (record.mode === 'model') {
          result = await contentApi.previewModel(
            record.brandId,
            record.id,
            {
              ...input,
              ...(previewModelIdentity.value
                ? { model_identity: previewModelIdentity.value }
                : {}),
            },
            controller.signal,
          );
        } else {
          result = await contentApi.preview(
            record.brandId,
            record.id,
            input,
            controller.signal,
          );
        }
        if (!controller.signal.aborted) {
          scrollTop = frame.value?.contentDocument?.defaultView?.scrollY ?? 0;
          previewInheritedLayout.value = result.inherited_layout;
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

function refreshTranslationPreview() {
  previewRefresh.value++;
  if (!changed.value) resources.reload();
  emit('translationsChanged');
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
  form.value = undefined;
  setQrSettingsPanel('content');
  translations.value = undefined;
  pageLayout.value = {};
  qrTitles.value = {};
  inheritedLayout.value = {};
  previewInheritedLayout.value = undefined;
  canAdoptLayout.value = false;
  adoptLayout.value = false;
  version.value = 0;
  baseline.value = '';
  html.value = '';
  previewLocale.value = undefined;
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

function pickTitles(layout?: ScanPageLayout): ScanPageTitles {
  return { h1: layout?.h1, title: layout?.title };
}

function loadPageLayout(draft: {
  can_adopt_layout?: boolean;
  inherited_layout?: ScanPageLayout;
  layout?: ScanPageLayout;
  title_overrides?: ScanPageTitles;
}) {
  pageLayout.value = draft.layout ?? {};
  qrTitles.value = draft.title_overrides ?? pickTitles(draft.layout);
  inheritedLayout.value = draft.inherited_layout ?? {};
  previewInheritedLayout.value = undefined;
  canAdoptLayout.value = draft.can_adopt_layout ?? false;
  adoptLayout.value = false;
}

function updatePageLayout(next: ScanPageLayout) {
  if (!form.value || contentDisabled.value) return;
  if (target.value?.mode === 'qr') {
    pageLayout.value = updateQrLayout(form.value, pageLayout.value, next);
  } else if (target.value?.mode === 'batch') {
    pageLayout.value = updateBatchLayout(
      form.value,
      currentInheritedLayout.value,
      pageLayout.value,
      next,
    );
  }
}

function moveSection(offset: number, event: MouseEvent) {
  const order = form.value?.content.order;
  if (!order || contentDisabled.value) return;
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
  if (!content || contentDisabled.value || content.custom_sections.length >= 20)
    return;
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
  const keys = isQrEditor.value && complianceKeys.includes(key)
    ? complianceKeys.filter((id) => content?.order.includes(id))
    : [key];
  const roles = keys.flatMap((id) => contentAttachmentRole[id] ?? []);
  if (
    !content?.order.includes(key) ||
    contentDisabled.value ||
    (roles.length &&
      !canEditAttachments.value &&
      form.value?.attachments.some((item) =>
        roles.some((role) => belongsToContentRole(item, role)),
      )) ||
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
      if (current?.content !== content || contentDisabled.value) return;
      const position = content.order.indexOf(key);
      if (position === -1) return;
      const previousImageSlots = contentImageSlots(content);
      if (layout.value?.sections.some((item) => item.key === key)) {
        content.removed_sections = [...(content.removed_sections ?? []), ...keys];
        for (const id of keys) delete content.sections[id];
        if (roles.length) {
          current.attachments = current.attachments.filter(
            (item) =>
              previousImageSlots.has(item.slot_key) ||
              !roles.some((role) => belongsToContentRole(item, role)),
          );
        }
      } else {
        content.custom_sections = content.custom_sections.filter(
          (item) => item.id !== key,
        );
      }
      const remainingImageSlots = contentImageSlots(content);
      current.attachments = current.attachments.filter(
        (item) =>
          !previousImageSlots.has(item.slot_key) ||
          remainingImageSlots.has(item.slot_key),
      );
      if (keys.some((id) => pageLayout.value.required_fields?.[id])) {
        const requiredFields = { ...pageLayout.value.required_fields };
        for (const id of keys) delete requiredFields[id];
        pageLayout.value = {
          ...pageLayout.value,
          required_fields: requiredFields,
        };
      }
      content.order = content.order.filter((id) => !keys.includes(id));
      if (
        selectedSection.value === key &&
        !(target.value?.mode === 'model' && key === 'basic')
      ) {
        const order = isQrEditor.value ? groupedSectionKeys(content.order) : content.order;
        selectedSection.value = order[position] ?? order.at(-1) ?? 'summary';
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

function showQrTranslations() {
  qrTab.value = 'translations';
}

async function focusTranslations() {
  showQrTranslations();
  await nextTick();
  translationArea.value?.focus();
}

async function focusRequiredField(field: MissingScanField) {
  setQrSettingsPanel('content');
  const summarySources: Record<string, [string, string]> = {
    battery_category: ['basic', 'battery_category'],
    chemistry: ['basic', 'chemistry'],
    manufacturer_name: ['manufacturer', 'name'],
    model: ['basic', 'model'],
    product_name: ['basic', 'product_name'],
  };
  const source =
    field.section === 'summary' ? summarySources[field.key] : undefined;
  selectedSection.value =
    source?.[0] ??
    (field.section === 'specifications' &&
    [
      'approximate_weight',
      'rated_capacity',
      'nominal_energy',
      'rated_voltage',
    ].includes(field.key)
      ? 'basic'
      : field.section === 'reports' && form.value?.content.sections.declaration
        ? 'declaration'
        : field.section);
  await nextTick();
  const input = workspace.value?.querySelector<HTMLElement>(
    `[data-content-field="${CSS.escape(source?.[1] ?? field.key)}"]`,
  );
  input?.scrollIntoView({ block: 'center' });
  (
    input?.querySelector<HTMLElement>(
      'input:not([disabled]), textarea:not([disabled]), button:not([disabled])',
    ) ?? input
  )?.focus({ preventScroll: true });
}

function describeRequiredField(field: MissingScanField) {
  const section = layoutSections.value.find(({ key }) => key === field.section);
  const item = [
    ...(section?.fields ?? []),
    ...(section?.summaryIdentity ?? []),
    ...(section?.summaryMetadata ?? []),
  ].find(({ key }) => key === field.key);
  return `${section?.label || field.section_label} / ${item?.label || field.label}`;
}

function applyImportedContent(draft: ModelQrImportPreview) {
  if (target.value?.mode !== 'qr' || !layout.value || contentDisabled.value)
    return;
  form.value = {
    attachments: draft.attachments,
    basic_info: draft.basic_info,
    content: completeContent(layout.value, draft.content),
    locale: draft.locale,
  };
  pageLayout.value = draft.layout ?? {};
  qrTitles.value = draft.title_overrides ?? pickTitles(draft.layout);
  setQrSettingsPanel('content');
  selectedSection.value = nav.value.some(
    ({ key }) => key === selectedSection.value,
  )
    ? selectedSection.value
    : 'summary';
}

const conflictRows = shallowRef<string[][]>();
const comparing = ref(false);
watch(target, () => { conflictRows.value = undefined; });

async function compareDraft() {
  const record = target.value;
  if (!record || comparing.value || !baseline.value) return;
  comparing.value = true;
  try {
    const loaded = await getDraft(record, new AbortController().signal);
    if (!loaded || target.value !== record) return;
    const original = JSON.parse(baseline.value);
    const latest = loaded.draft;
    const changes: string[][] = [];
    function collect(path: string, a: unknown, b: unknown, c: unknown) {
      if (JSON.stringify(a) === JSON.stringify(b) && JSON.stringify(a) === JSON.stringify(c)) return;
      const values = [a,b,c];
      if (values.every(value => value === null || value === undefined || typeof value === 'object')) {
        const keys = new Set(values.flatMap(value => Object.keys(value ?? {})));
        if (keys.size) {
          for (const key of keys) {
            const [old, current, proposed] = values.map(value => (value as Record<string, unknown> | undefined)?.[key]);
            collect(path ? path + ' · ' + key : key, old, current, proposed);
          }
          return;
        }
      }
      changes.push([path, ...values.map(value => value == null ? '—' : typeof value === 'string' ? value : JSON.stringify(value))]);
    }
    const keys = Object.keys(original);
    collect('', original, Object.fromEntries(keys.map(key => [key, Reflect.get(latest, key)])), payload.value);
    conflictRows.value = changes;
  } catch {
    error.value = $t('catalog.loadFailed');
  } finally {
    comparing.value = false;
  }
}

const validationMessage = ref('');
watch([signature, selectedSection, qrTab], () => {
  validationMessage.value = '';
}, { flush: 'sync' });

function validateContent() {
  if (!layout.value || !form.value) return true;
  const issue = contentIssue(layout.value, form.value.content, form.value.attachments);
  if (!issue) return true;
  const key = isQrEditor.value && issue.section === 'reports' && form.value.content.sections.declaration
    ? 'declaration' : issue.section;
  const section = nav.value.find((item) => item.key === key)?.label;
  setQrSettingsPanel('content');
  selectedSection.value = key;
  const field = [
    section,
    issue.row && $t('content-editor.rowNumber', { index: issue.row }),
    issue.label ? displayLabel(issue.label) : issue.name,
  ].filter(Boolean).join(' · ');
  validationMessage.value = issue.attachment
    ? $t('content-editor.missingFileName', { section })
    : $t('content-editor.invalidLink', { field });
  void nextTick(() => {
    const container = workspace.value?.querySelector<HTMLElement>(
      `[data-content-field="${CSS.escape(issue.field)}"]`,
    );
    container?.scrollIntoView({ block: 'center' });
    container?.querySelector<HTMLElement>('input:not([type=checkbox]), textarea')?.focus();
  });
  return false;
}

async function save() {
  const record = target.value;
  const input = payload.value;
  if (!record || !input || editorDisabled.value) return;
  if (!validateContent()) return;
  const changedIdentity = modelIdentityChange.value;
  if (changedIdentity && !changedIdentity.brand_model) {
    selectedSection.value = 'basic';
    error.value = $t('catalog.modelRequired');
    return;
  }
  if (
    input.content.custom_sections.some((item) => !item.title.trim()) ||
    [
      ...Object.values(input.content.sections).flatMap((item) => item.custom),
      ...input.content.custom_sections.flatMap((item) => item.fields),
    ].some((item) => hasCustomFieldValue(item) && !item.label.trim())
  ) {
    error.value = $t('content-editor.requiredSection');
    return;
  }
  await persist(
    async () => {
      if (record.mode === 'qr') {
        const result = await modelQrApi.save(
          record.brandId,
          record.modelId,
          record.id,
          version.value,
          input,
        );
        version.value = result.version;
        loadPageLayout(result);
      } else if (record.mode === 'batch') {
        const result = await contentApi.saveBatch(
          record.brandId,
          record.id,
          version.value,
          input,
        );
        version.value = result.version;
        batch.value = result.batch;
        loadPageLayout(result);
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
        loadPageLayout(result);
      }
    },
    () => {
      baseline.value = signature.value;
      emit('saved');
      if (launchingPreview) void goToPublication();
    },
    (reason) => {
      if (getApiErrorCode(reason) === 'VALIDATION_FAILED') {
        validationMessage.value = error.value;
        error.value = '';
      }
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
  close: closeWithoutDiscard,
  confirmDiscard,
  describeRequiredField,
  focusRequiredField,
  focusTranslations,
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
            showCancelButton: target?.mode !== 'qr',
            showConfirmButton: !editorDisabled && !!form,
            submitting: saving,
            title: $t('content-editor.batchEdit'),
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
      ref="workspace"
      class="content-workspace h-full min-h-0"
      :class="{
        'rounded-lg border border-border': embedded,
        'qr-workspace': isQrEditor,
        'qr-workspace-translations': isQrEditor && qrTab === 'translations',
      }"
    >
      <div class="content-edit-area min-w-0 overflow-auto">
        <div
          class="content-edit-header grid grid-cols-1 border-b border-border px-5 py-4"
          :class="isQrEditor ? 'gap-4' : 'gap-3'"
        >
          <div class="flex flex-wrap items-center gap-2">
            <strong>{{ target.brandName }}</strong>
            <template v-if="batch"
              ><span>{{ batch.brand_model }} / {{ batch.color_name }}</span
              ><Tag
                >{{ batch.batch_code }} · {{ batch.manufacture_month }}</Tag
              ></template
            >
            <span v-else-if="target.mode === 'qr'">{{ target.modelName }}</span>
            <span v-else-if="model">{{ model.brand_model }}</span>
            <Tag v-if="version">{{
              $t('content-editor.sourceVersion', { version })
            }}</Tag>
            <Tag v-if="source" color="blue">{{ source }}</Tag>
            <Tag v-if="changed" color="orange">{{
              $t('content-editor.unsaved')
            }}</Tag>
          </div>
          <div v-if="target.mode === 'qr'" class="qr-tools flex flex-wrap items-center gap-3">
            <ScanContentExchange
              :key="target.id"
              :brand-id="target.brandId"
              :model-id="target.modelId"
              :qr-id="target.id"
              :changed="changed"
              :import-disabled="contentDisabled"
              @imported="applyImportedContent"
            />
            <slot name="qr-actions"></slot>
          </div>
          <slot
            v-if="target.mode === 'model'"
            name="model-source"
            :has-saved-content="hasSavedModelContent"
          ></slot>
          <slot
            v-if="target.mode === 'qr'"
            name="qr-details"
            :version="version"
          ></slot>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
            <label class="flex max-w-full flex-wrap items-center gap-3">
              {{ $t('content-editor.sourceLanguage') }}
              <Select
                :value="previewLocale ?? form.locale"
                @update:value="selectLanguage(String($event))"
                :aria-label="$t('content-editor.sourceLanguage')"
                :disabled="editorDisabled && !hasTranslations"
                :options="sourceLanguageOptions"
                :virtual="false"
                class="w-56"
                option-filter-prop="label"
                show-search
              />
            </label>
            <Tag v-if="translatedView" :color="outdatedPreview ? 'orange' : 'blue'">
              {{ $t(outdatedPreview ? 'content-editor.outdatedView' : 'content-editor.translationView') }}
            </Tag>
            <span v-if="!translationTarget" class="text-xs text-muted-foreground">{{
              $t('content-editor.sourceLanguageAvailability')
            }}</span>
          </div>
        </div>
        <Alert
          v-if="validationMessage || error || stale || readOnly"
          class="mx-5 mt-4"
          show-icon
          :type="validationMessage || error || stale ? 'warning' : 'info'"
          :message="
            stale
              ? $t('content-editor.conflict')
              : validationMessage || error || $t('content-editor.readOnly')
          "
        >
          <template v-if="stale" #action>
            <Button size="small" class="mr-2" :loading="comparing" @click="compareDraft">
              {{ $t('management-requests.comparison') }}
            </Button>
            <Button size="small" @click="loadLatest()"
              ><template #icon
                ><RotateCw aria-hidden="true" class="size-4" /></template
              >{{ $t('content-editor.reloadDraft') }}</Button
            ></template
          >
        </Alert>
        <div
          v-if="isQrEditor"
          class="flex flex-col items-start gap-4 px-5 py-4"
        >
          <Segmented
            v-if="translationTarget"
            :aria-label="$t('content-editor.qrSettings')"
            :options="[
              { label: $t('content-editor.qrSettings'), value: 'settings' },
              { label: $t('scan-translations.tab'), value: 'translations' },
            ]"
            :value="qrTab === 'translations' ? 'translations' : 'settings'"
            @change="
              $event === 'translations'
                ? showQrTranslations()
                : setQrSettingsPanel(qrSettingsPanel)
            "
          />
          <ScanEditorSwitch
            v-if="qrTab !== 'translations'"
            :label="$t('content-editor.qrSettings')"
            :model-value="qrSettingsPanel"
            @update:model-value="setQrSettingsPanel"
          />
        </div>
        <component
          :is="hasLayoutTab ? Tabs : 'div'"
          v-bind="hasLayoutTab ? { activeKey: qrTab } : {}"
          class="px-5"
          @update:active-key="qrTab = String($event)"
        >
          <component
            :is="hasLayoutTab ? TabPane : 'div'"
            v-show="!isQrEditor || qrTab === 'content'"
            key="content"
            v-bind="hasLayoutTab ? { tab: $t('content-editor.qrContent') } : {}"
          >
            <div
              class="grid items-start gap-4 pb-5"
              :class="{ 'content-fields-layout': !isQrEditor }"
            >
              <Form v-if="isQrEditor" class="min-w-0" layout="vertical">
                <FormItem
                  :class="{ '!mb-0': contentDisabled }"
                  :html-for="qrSectionSelectId"
                  :label="$t('scan-template.chooseSection')"
                >
                  <Select
                    :id="qrSectionSelectId"
                    :value="selectedSection"
                    :options="qrSectionOptions"
                    :virtual="false"
                    @update:value="selectedSection = String($event)"
                  />
                </FormItem>
                <Space v-if="!contentDisabled" wrap>
                  <Button
                    size="small"
                    :disabled="form.content.custom_sections.length >= 20"
                    @click="addSection"
                  >
                    <template #icon>
                      <Plus aria-hidden="true" class="size-4" />
                    </template>
                    {{ $t('content-editor.addSection') }}
                  </Button>
                  <Button
                    v-if="selectedQrSection?.number"
                    size="small"
                    danger
                    @click="confirmSectionRemoval(selectedSection)"
                  >
                    <template #icon>
                      <SquareMinus aria-hidden="true" class="size-4" />
                    </template>
                    {{ $t('content-editor.removeSection') }}
                  </Button>
                </Space>
              </Form>
              <nav
                v-else
                class="content-navigation grid gap-1"
                :aria-label="$t('content-editor.sectionNavigation')"
              >
                <div
                  v-for="item in nav"
                  :key="item.key"
                  class="content-navigation-item relative min-w-0 max-w-full rounded-md"
                  :class="{
                    'content-navigation-item-sortable':
                      item.number &&
                      selectedSection === item.key &&
                      !contentDisabled,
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
                      !contentDisabled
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
                  v-if="!contentDisabled"
                  size="small"
                  class="mt-2"
                  :disabled="form.content.custom_sections.length >= 20"
                  @click="addSection"
                  ><template #icon
                    ><Plus aria-hidden="true" class="size-4" /></template
                  >{{ $t('content-editor.addSection') }}</Button
                >
              </nav>
              <div class="min-w-0 space-y-3">
                <ModelIdentificationFields
                  v-if="model && modelNames && selectedSection === 'basic'"
                  v-model:names="modelNames"
                  v-model:hidden="form.content.basic_hidden"
                  :brand-name="
                    resources.data.value?.publicBrandName ?? target.brandCode
                  "
                  :identity-disabled="editorDisabled || !canEditIdentity"
                  :visibility-disabled="contentDisabled"
                  :model="model"
                />
                <ContentSectionForm
                  v-for="(sectionKey, index) in editingSections"
                  :key="(previewLocale ?? '') + sectionKey"
                  :model-value="translatedView?.draft.content ?? form.content"
                  :attachments="translatedView?.draft.attachments ?? form.attachments"
                  :units="displayUnits"
                  :display-locale="isQrEditor ? contentLocale : undefined"
                  @update:model-value="!translatedView && (form.content = $event)"
                  @update:attachments="!translatedView && (form.attachments = $event)"
                  :active="sectionKey"
                  :combined="editingSections.length > 1"
                  :continuation="index > 0"
                  :basic="translatedView?.draft.basic_info ?? form.basic_info"
                  :brand-id="target.brandId"
                  :content-only="target.mode === 'qr'"
                  :disabled="contentDisabled"
                  :attachments-disabled="contentDisabled || !canEditAttachments"
                  :identity="editorIdentity"
                  :layout="translatedView?.schema ?? layout"
                  :page-layout="isQrEditor ? currentPageLayout : undefined"
                  @update:page-layout="$event && updatePageLayout($event)"
                />
              </div>
            </div>
          </component>
          <component
            :is="hasLayoutTab ? TabPane : 'div'"
            v-show="!isQrEditor || qrTab === 'layout'"
            key="layout"
            :class="{ 'pb-5': isQrEditor }"
            v-bind="hasLayoutTab ? { tab: $t('scan-template.pageLayout') } : {}"
          >
            <Checkbox
              v-if="
                target.mode === 'batch' && canAdoptLayout && !contentDisabled
              "
              v-model:checked="adoptLayout"
              class="mb-4"
            >
              {{ $t('scan-template.adoptCurrentLayout') }}
            </Checkbox>
            <Form layout="vertical" :disabled="contentDisabled">
              <ScanPageTitleFields
                v-model="titleOverrides"
                :disabled="contentDisabled"
                :inherited="currentInheritedLayout"
                :qr="target.mode === 'qr'"
              />
            </Form>
            <ScanPageLayoutFields
              v-if="target.mode !== 'model'"
              :model-value="currentPageLayout"
              :disabled="contentDisabled"
              :sections="layoutSections"
              :display-locale="isQrEditor ? contentLocale : undefined"
              hide-titles
              :include-empty-sections="isQrEditor"
              :section="isQrEditor ? selectedSection : undefined"
              @update:section="isQrEditor && (selectedSection = $event ?? 'basic')"
              @update:model-value="updatePageLayout"
            />
          </component>
          <section
            v-if="translationTarget"
            v-show="qrTab === 'translations'"
            key="translations"
            ref="translationArea"
            :aria-label="$t('scan-translations.tab')"
            class="pb-5"
            tabindex="-1"
          >
            <ScanTranslationPanel
              :key="translationTarget.qrId"
              :blocked="changed || stale"
              :readonly="editorDisabled || !canEditContent"
              :target="translationTarget"
              :version="version"
              @changed="refreshTranslationPreview"
              @loaded="translations = $event"
              @preview="selectLanguage"
            />
          </section>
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
          <Space wrap>
            <Select
              v-if="translationTarget && previewLanguageOptions.length > 1"
              :value="previewLocale ?? form.locale"
              @update:value="selectLanguage($event ? String($event) : undefined)"
              :aria-label="$t('scan-translations.previewLanguage')"
              :disabled="changed"
              :options="previewLanguageOptions"
              :placeholder="$t('scan-translations.previewLanguage')"
              class="w-44"
              size="small"
              allow-clear
            />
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
      <slot
        v-if="target?.mode === 'qr' && form"
        name="qr-before-save"
        :version="version"
        :blocked="qrActionsBlocked"
      ></slot>
      <Button
        v-if="batch"
        :disabled="saving || (changed && editorDisabled)"
        @click="goToPublication"
        ><template #icon><Eye aria-hidden="true" class="size-4" /></template
        >{{ $t('publication.preview') }}</Button
      >
    </template>
    <template #confirmIcon><Save aria-hidden="true" class="size-4" /></template>
    <template #append-footer>
      <slot
        v-if="target?.mode === 'qr' && form"
        name="qr-after-save"
        :version="version"
        :blocked="qrActionsBlocked"
      ></slot>
    </template>
  </component>
  <Modal :open="!!conflictRows" :title="$t('management-requests.comparison')" :width="1000"
    :ok-text="$t('management-requests.reload')" :cancel-text="$t('management-requests.keep')" centered
    @cancel="conflictRows = undefined" @ok="conflictRows = undefined; loadLatest()">
    <div class="max-h-[65vh] overflow-auto">
      <table class="w-full min-w-[680px] table-fixed text-left text-sm">
        <thead class="sticky top-0 bg-card"><tr>
          <th v-for="column in ['field','current','latest','proposed']" :key="column" class="p-3">{{ $t('management-requests.' + column) }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="(row, i) in conflictRows" :key="i" class="border-t border-border align-top">
            <td v-for="(cell,j) in row" :key="j" class="whitespace-pre-wrap break-all p-3">{{ cell }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </Modal>
</template>

<style scoped>
.qr-tools :deep(.ant-btn) {
  display: inline-flex;
  gap: 0.45rem;
  align-items: center;
  justify-content: center;
  max-width: 100%;
  height: auto;
  min-height: 2.125rem;
  padding: 0.35rem 0.75rem;
  white-space: normal;
  color: var(--tool-color);
  background: color-mix(in srgb, currentColor 6%, transparent);
  border-color: color-mix(in srgb, currentColor 26%, transparent);
  box-shadow: none;
}
.qr-tools :deep(.ant-btn:hover) {
  background: color-mix(in srgb, currentColor 12%, transparent);
  border-color: currentColor;
}
.qr-tools :deep(.ant-btn svg) {
  flex-shrink: 0;
}
.qr-tools {
  --exchange: #087567;
  --comparison: #1d5db4;
  --history: #7141ae;
}
:global(.dark .qr-tools) {
  --exchange: #5eead4;
  --comparison: #93c5fd;
  --history: #c4b5fd;
}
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
@media (min-width: 761px) {
  .qr-workspace {
    grid-template-columns: minmax(22.5rem, 30%) minmax(0, 1fr);
  }

  .qr-workspace-translations {
    grid-template-columns: minmax(22.5rem, 1.2fr) minmax(0, 1fr);
  }
}
</style>
