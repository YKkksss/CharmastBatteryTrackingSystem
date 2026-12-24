<script lang="ts" setup>
import type {
  BrandTemplateOperation,
  BrandTemplateRevision,
  NamedBrandPageTemplate,
  ScanLayoutSample,
  ScanPageLayout,
} from '#/api/core/brand-page-template';
import type { BrandWorkspace } from '#/api/core/brands';

import { computed, ref, shallowRef, watch } from 'vue';

import { Check, Plus, RotateCw, SquarePen, Trash2 } from '@vben/icons';
import { useI18n } from '@vben/locales';

import {
  Alert,
  Button,
  Card,
  Checkbox,
  Input,
  message,
  Modal,
  Segmented,
  Select,
  Skeleton,
} from 'ant-design-vue';

import { brandPageTemplateApi } from '#/api/core/brand-page-template';
import { contentApi } from '#/api/core/product-content';
import { scanTemplateReviewApi } from '#/api/core/scan-template-reviews';
import { getApiErrorCode, getApiMessage } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import { useCatalogLoad } from '#/views/catalog/catalog-state';
import ScanPageLayoutFields from '#/views/catalog/scan-page-layout-fields.vue';
import { scanPageSections } from '#/views/catalog/scan-page-layout-options';
import ScanTemplateImpact from '#/views/catalog/scan-template-impact.vue';
import ScanTranslationPanel from '#/views/catalog/scan-translation-panel.vue';

import BrandPageTemplateHistory from './brand-page-template-history.vue';
import BrandPageTemplatePreview from './brand-page-template-preview.vue';
import GenericScanStyleEditor from './generic-scan-style-editor.vue';

type LayoutView = 'active' | 'approved' | 'draft';

type ImpactRequest =
  | { brand: string; operation: BrandTemplateOperation; activate: boolean }
  | { reviewId: string };

type Dialog =
  | { type: 'activate' | 'delete'; target: NamedBrandPageTemplate }
  | { type: 'approve' | 'return'; target: NamedBrandPageTemplate }
  | { type: 'create' | 'submit' }
  | { type: 'discard'; next: () => void }
  | { type: 'restore'; revision: BrandTemplateRevision };

const props = defineProps<{ brand: BrandWorkspace; visible: boolean }>();
const emit = defineEmits<{ showAssets: [] }>();

const { locale } = useI18n();
const { administrator, allows } = useStaffPermissions();
const brandId = computed(() => props.brand.id);
const templates = useCatalogLoad(brandId, brandPageTemplateApi.list);
const layout = useCatalogLoad(brandId, (_id, signal) =>
  contentApi.layout(signal),
);
const layoutSample = shallowRef<ScanLayoutSample>();
const sections = computed(() =>
  scanPageSections(layout.data.value, locale.value, layoutSample.value, 'brand'),
);
const items = computed(
  () => templates.data.value?.items.filter((item) => !item.is_archived) ?? [],
);
const active = computed(() => items.value.find((item) => item.is_active));
const selectedId = ref<string>();
const creating = ref(false);
const selected = computed(() =>
  items.value.find((item) => item.id === selectedId.value),
);
const draft = shallowRef<ScanPageLayout>({});
const view = ref<LayoutView>('draft');
const pending = computed(() => selected.value?.review?.status === 'pending');
const originalLayout = computed<ScanPageLayout>(() => {
  const item = selected.value;
  if (!item && !creating.value) return {};
  const source =
    view.value === 'draft' && item?.is_active
      ? item.draft ?? item.active
      : item?.[view.value];
  const defaults = templates.data.value?.content_defaults;
  if (!defaults) return source ?? {};
  const saved = source?.content_defaults;
  if (!saved) return { ...source, content_defaults: defaults };
  if (Object.keys(saved).length === 0) return source ?? {};
  const merged = { ...saved };
  for (const key of ['specifications', 'safety']) {
    const section = defaults[key];
    if (section) merged[key] ??= section;
  }
  if (defaults.category) {
    merged.category = {
      ...defaults.category,
      ...saved.category,
      field_values: {
        ...defaults.category.field_values,
        ...saved.category?.field_values,
      },
    };
  }
  return { ...source, content_defaults: merged };
});
const dirty = computed(
  () => JSON.stringify(draft.value) !== JSON.stringify(originalLayout.value),
);
const busy = ref(false);
const error = ref('');
const showHistory = ref(false);
const templatePanel = ref<'content' | 'style'>('content');
const showTranslations = ref(false);
const translationLocale = ref<string>();
const translationLocales = ref<string[]>([]);
const translationRefresh = ref(0);
const translationTarget = computed(() =>
  selected.value?.draft != null && view.value === 'draft'
    ? { brandId: brandId.value, templateId: selected.value.id }
    : undefined,
);
watch([selectedId, view], () => {
  showTranslations.value = false;
  translationLocale.value = undefined;
  translationLocales.value = [];
});
watch(dirty, (value) => {
  if (value) translationLocale.value = undefined;
});
const canEdit = computed(
  () => props.brand.status === 'active' && allows('brand.draft.edit'),
);
const canStartEditing = computed(
  () => canEdit.value && selected.value?.is_active && view.value === 'active',
);
const canEditLayout = computed(
  () =>
    canEdit.value &&
    !pending.value &&
    (creating.value ||
      (selected.value &&
        (view.value === 'draft' ||
          (view.value === 'approved' &&
            !selected.value.is_active &&
            selected.value.draft === null)))),
);
const canSaveDraft = computed(
  () =>
    canEditLayout.value &&
    !busy.value &&
    !templates.loading.value &&
    (dirty.value || creating.value),
);
const canSubmitDraft = computed(
  () =>
    canEditLayout.value &&
    !busy.value &&
    !templates.loading.value &&
    !creating.value &&
    !dirty.value &&
    selected.value?.draft != null &&
    view.value === 'draft',
);
const approvedDiffersFromActive = computed(
  () =>
    selected.value?.active_revision_id !== selected.value?.approved_revision_id,
);
const canActivate = computed(() => {
  const item = selected.value;
  return Boolean(
    canEdit.value &&
    item &&
    item.approved !== null &&
    item.draft === null &&
    !pending.value &&
    !busy.value &&
    !dirty.value &&
    (!item.is_active ||
      (approvedDiffersFromActive.value && view.value === 'approved')),
  );
});
const canDeleteSelected = computed(() => {
  const item = selected.value;
  return (
    canEdit.value &&
    !busy.value &&
    !templates.loading.value &&
    !dirty.value &&
    item != null &&
    !item.is_default &&
    !item.is_active &&
    !pending.value
  );
});
const deletionProtection = computed(() => {
  if (selected.value?.is_default) return $t('scan-template.defaultProtected');
  if (selected.value?.is_active) return $t('scan-template.activeProtected');
  return undefined;
});
const viewOptions = computed(() => {
  const item = selected.value;
  if (!item) return [];
  const result: LayoutView[] = [];
  if (item.is_active) result.push('active');
  if (
    item.approved !== null &&
    (!item.is_active || approvedDiffersFromActive.value)
  ) {
    result.push('approved');
  }
  if (item.draft !== null || view.value === 'draft') result.push('draft');
  return result.map((mode) => ({
    label: $t(
      mode === 'draft' && pending.value
        ? 'scan-template.reviewDraftView'
        : `scan-template.views.${mode}`,
    ),
    value: mode,
  }));
});
const preview = shallowRef<{ label: string; revisionId: string }>();
const dialog = shallowRef<Dialog>();
const name = ref('');
const reason = ref('');
const activateOnApproval = ref(false);
const impactRequest = computed<ImpactRequest | undefined>(() => {
  const current = dialog.value;
  if (current?.type === 'approve' || current?.type === 'return') {
    const reviewId = current.target.review?.id;
    return reviewId ? { reviewId } : undefined;
  }
  if (current?.type === 'submit' || current?.type === 'activate' || current?.type === 'delete') {
    return {
      brand: brandId.value,
      operation: current.type === 'submit' ? 'content' : current.type,
      activate: current.type === 'submit' && activateOnApproval.value,
    };
  }
});
const impact = useCatalogLoad(impactRequest, (request, signal) =>
  'reviewId' in request
    ? scanTemplateReviewApi.impact(request.reviewId, signal)
    : brandPageTemplateApi.impact(request.brand, request.operation, request.activate, signal),
);
const impactUnavailable = computed(() => Boolean(
  impactRequest.value && (impact.loading.value || impact.error.value || !impact.data.value),
));
const reviewOperations = {
  activate: 'scan-template.enableOperation',
  content: 'scan-template.contentOperation',
  delete: 'scan-template.deleteOperation',
};
const confirmText = {
  activate: 'scan-template.requestEnable',
  approve: 'scan-template.approve',
  create: 'scan-template.save',
  delete: 'scan-template.requestDelete',
  discard: 'scan-template.discard',
  restore: 'scan-template.restoreDraft',
  return: 'scan-template.return',
  submit: 'scan-template.submit',
};
const dialogTitles = {
  activate: 'scan-template.enableTitle',
  approve: 'scan-template.approve',
  create: 'scan-template.createTitle',
  delete: 'scan-template.deleteTitle',
  discard: 'scan-template.discardTitle',
  restore: 'scan-template.replaceDraftTitle',
  return: 'scan-template.return',
  submit: 'scan-template.submit',
};

defineExpose({
  canEditLayout,
  canSaveDraft,
  canSubmitDraft,
  isBusy: busy,
  isDirty: dirty,
  requestDraftReview,
  save,
});

function templateName(item: NamedBrandPageTemplate) {
  return item.is_default ? $t('scan-template.defaultTemplate') : item.name;
}

function optionLabel(item: NamedBrandPageTemplate) {
  const label = templateName(item);
  if (item.is_active) return `${label} · ${$t('scan-template.inUse')}`;
  if (item.review?.status === 'pending') {
    return `${label} · ${$t('scan-template.revisionStatus.pending')}`;
  }
  if (item.draft !== null)
    return `${label} · ${$t('scan-template.draftStatus')}`;
  return label;
}

const options = computed(() =>
  items.value.map((item) => ({
    label: optionLabel(item),
    value: item.id,
  })),
);
const activePreview = computed(() =>
  active.value?.active_revision_id
    ? { label: optionLabel(active.value), revisionId: active.value.active_revision_id }
    : active.value
      ? { label: optionLabel(active.value), layout: active.value.active ?? {} }
      : undefined,
);
const previewLabel = computed(() => {
  const item = selected.value;
  if (!item) return $t('scan-template.newTemplate');
  if (dirty.value || (view.value === 'draft' && item.draft === null))
    return $t('scan-template.draft');
  if (view.value === 'active') return optionLabel(item);
  if (view.value === 'draft') {
    const status = pending.value
      ? 'scan-template.revisionStatus.pending'
      : 'scan-template.draftStatus';
    return `${templateName(item)} · ${$t(status)}`;
  }
  return templateName(item);
});
const selectedPreview = computed(() => {
  const label = previewLabel.value;
  const item = selected.value;
  const revisionId = view.value === 'active' ? item?.active_revision_id
    : view.value === 'approved' ? item?.approved_revision_id
    : undefined;
  return revisionId && !dirty.value
    ? { label, revisionId }
    : { label, layout: draft.value, templateId: dirty.value ? undefined : translationTarget.value?.templateId };
});

function setView(next: LayoutView) {
  view.value = next;
  draft.value = structuredClone(originalLayout.value);
}

function selectView(value: number | string) {
  const next = viewOptions.value.find((option) => option.value === value);
  if (next && next.value !== view.value) {
    withDiscardPrompt(() => setView(next.value));
  }
}

function openTemplate(item: NamedBrandPageTemplate, preferred?: LayoutView) {
  creating.value = false;
  if (selectedId.value !== item.id) showHistory.value = false;
  selectedId.value = item.id;
  if (preferred) setView(preferred);
  else if (item.is_active) setView('active');
  else setView(item.draft === null ? 'approved' : 'draft');
}

function openActive() {
  const item = active.value ?? items.value[0];
  if (item) openTemplate(item);
  else {
    selectedId.value = undefined;
    draft.value = {};
  }
}

watch(templates.data, () => {
  if (!creating.value && !selected.value && !dirty.value) openActive();
});

watch(
  () => props.visible,
  (visible) => {
    if (visible && templates.data.value && !dirty.value && !busy.value)
      reload();
  },
);

function withDiscardPrompt(next: () => void) {
  if (busy.value) return;
  error.value = '';
  if (dirty.value) dialog.value = { type: 'discard', next };
  else next();
}

function selectTemplate(id: unknown) {
  if (id === selectedId.value) return;
  const item = items.value.find((record) => record.id === id);
  if (item) withDiscardPrompt(() => openTemplate(item));
}

function startNew() {
  withDiscardPrompt(() => {
    creating.value = true;
    selectedId.value = undefined;
    showHistory.value = false;
    setView('draft');
  });
}

function requestDelete() {
  const item = selected.value;
  if (item && canDeleteSelected.value) openDialog({ type: 'delete', target: item });
}

function requestSelectedDeletion(event: KeyboardEvent) {
  if (event.altKey && event.key === 'Delete') requestDelete();
}

function openDialog(next: Dialog) {
  error.value = '';
  name.value = '';
  reason.value = '';
  activateOnApproval.value = false;
  dialog.value = next;
}

function closeDialog() {
  if (busy.value) return;
  error.value = '';
  dialog.value = undefined;
}

function previewRevision(record: BrandTemplateRevision) {
  preview.value = {
    label: $t('scan-template.version', { version: record.revision_number }),
    revisionId: record.id,
  };
}

function toggleHistory(event: Event) {
  if (event.currentTarget instanceof HTMLDetailsElement) {
    showHistory.value = event.currentTarget.open;
  }
}

function updateTemplates(record: NamedBrandPageTemplate) {
  const updated = items.value.map((item) => {
    if (item.id === record.id) return record;
    if (record.is_active && item.is_active) {
      return {
        ...item,
        active: null,
        active_revision_id: null,
        is_active: false,
      };
    }
    return item;
  });
  if (!updated.some((item) => item.id === record.id)) updated.push(record);
  templates.data.value = { ...templates.data.value, items: updated };
}

async function mutate(
  request: () => Promise<NamedBrandPageTemplate>,
  success: string,
  preferred?: LayoutView,
) {
  if (busy.value || templates.loading.value) return;
  error.value = '';
  busy.value = true;
  try {
    const record = await request();
    const activeChanged = record.is_active && active.value?.id !== record.id;
    const updateSelection =
      dialog.value?.type === 'create' || selectedId.value === record.id;
    updateTemplates(record);
    if (updateSelection) {
      if (record.is_archived) openActive();
      else if (preferred === 'draft' && record.draft === null)
        openTemplate(record, record.approved === null ? undefined : 'approved');
      else openTemplate(record, preferred);
    }
    if (activeChanged) templates.reload();
    dialog.value = undefined;
    message.success($t(success));
  } catch (error_) {
    error.value = getApiMessage(error_, $t('catalog.saveFailed'));
    return getApiErrorCode(error_);
  } finally {
    busy.value = false;
  }
}

function save() {
  if (!canSaveDraft.value) return;
  if (creating.value) {
    openDialog({ type: 'create' });
    return;
  }
  const item = selected.value;
  if (!item) return;
  void mutate(
    () =>
      brandPageTemplateApi.save(
        brandId.value,
        item.id,
        draft.value,
        item.version,
      ),
    'scan-template.saved',
    'draft',
  );
}

function requestDraftReview() {
  if (canSubmitDraft.value) openDialog({ type: 'submit' });
}

async function submit(
  item: NamedBrandPageTemplate,
  operation: BrandTemplateOperation,
) {
  const digest = impact.data.value?.digest;
  if (!digest || impactUnavailable.value) return;
  const code = await mutate(
    () =>
      brandPageTemplateApi.submit(
        brandId.value,
        item.id,
        item.version,
        operation,
        activateOnApproval.value,
        digest,
      ),
    operation === 'content'
      ? 'scan-template.submitted'
      : 'scan-template.operationSubmitted',
    operation === 'content' ? 'draft' : undefined,
  );
  if (code === 'SCAN_TEMPLATE_IMPACT_CHANGED') impact.reload();
}

async function restore(revision: BrandTemplateRevision, replace = false) {
  const item = selected.value;
  if (!item || !canEdit.value || pending.value) return;
  if (!replace && (dirty.value || item.draft !== null)) {
    openDialog({ type: 'restore', revision });
    return;
  }
  const errorCode = await mutate(
    () =>
      brandPageTemplateApi.restore(
        brandId.value,
        item.id,
        revision.id,
        item.version,
        replace,
      ),
    'scan-template.restored',
    'draft',
  );
  if (!error.value) showHistory.value = false;
  if (!replace && errorCode === 'SCAN_TEMPLATE_RESTORE_REPLACE_DRAFT') {
    openDialog({ type: 'restore', revision });
  }
}

function confirmDialog() {
  const current = dialog.value;
  if (!current || impactUnavailable.value) return;
  switch (current.type) {
    case 'discard': {
      closeDialog();
      current.next();
      break;
    }
    case 'create': {
      if (!name.value.trim()) return;
      void mutate(
        () =>
          brandPageTemplateApi.create(
            brandId.value,
            name.value.trim(),
            draft.value,
          ),
        'scan-template.saved',
        'draft',
      );
      break;
    }
    case 'submit': {
      if (selected.value) void submit(selected.value, 'content');
      break;
    }
    case 'activate':
    case 'delete': {
      void submit(current.target, current.type);
      break;
    }
    case 'restore': {
      void restore(current.revision, true);
      break;
    }
    case 'approve':
    case 'return': {
      const item = current.target;
      const review = item.review;
      if (!review || (current.type === 'return' && !reason.value.trim()))
        return;
      void mutate(
        () =>
          brandPageTemplateApi.decide(
            brandId.value,
            item.id,
            review.id,
            item.version,
            {
              decision: current.type,
              reason: reason.value.trim(),
            },
          ),
        'scan-template.decisionSaved',
        current.type === 'return' && review.operation === 'content'
          ? 'draft'
          : undefined,
      );
      break;
    }
  }
}

function reload() {
  withDiscardPrompt(() => {
    creating.value = false;
    selectedId.value = undefined;
    draft.value = {};
    templates.reload();
    layout.reload();
  });
}
</script>

<template>
  <Alert
    v-if="(!dialog && error) || templates.error.value || layout.error.value"
    class="mb-4 shrink-0"
    type="error"
    :message="error || templates.error.value || layout.error.value"
    show-icon
  >
    <template #action>
      <Button size="small" :disabled="busy" @click="reload">
        <template #icon>
          <RotateCw class="size-4" aria-hidden="true" />
        </template>
        {{ $t('page.brand.reload') }}
      </Button>
    </template>
  </Alert>
  <Skeleton v-if="!templates.data.value && templates.loading.value" active />
  <div
    v-if="templates.data.value"
    class="template-editor flex min-h-0 flex-1 flex-col"
  >
    <div
      class="mb-4 flex shrink-0 flex-wrap items-center justify-between gap-3"
    >
      <div class="flex flex-wrap items-center gap-2">
        <label for="brand-template-select" class="sr-only">
          {{ $t('scan-template.templateSelect') }}
        </label>
        <Select
          id="brand-template-select"
          :value="selectedId"
          :aria-label="$t('scan-template.templateSelect')"
          :aria-keyshortcuts="canDeleteSelected ? 'Alt+Delete' : undefined"
          :disabled="busy || templates.loading.value"
          :options="options"
          :placeholder="$t('scan-template.newTemplate')"
          :virtual="false"
          class="w-64 max-w-full"
          option-filter-prop="label"
          show-search
          @update:value="selectTemplate"
          @keydown="requestSelectedDeletion"
        />
        <template v-if="canEdit">
          <Button
            v-if="canStartEditing"
            :disabled="busy || pending || templates.loading.value"
            @click="setView('draft')"
          >
            <template #icon>
              <SquarePen class="size-4" aria-hidden="true" />
            </template>
            {{ $t('scan-template.editActiveTemplate') }}
          </Button>
          <Button
            :disabled="!canActivate"
            @click="
              selected && openDialog({ type: 'activate', target: selected })
            "
          >
            <template #icon>
              <Check class="size-4" aria-hidden="true" />
            </template>
            {{ $t('scan-template.useTemplate') }}
          </Button>
          <Button :disabled="busy || creating" @click="startNew">
            <template #icon>
              <Plus class="size-4" aria-hidden="true" />
            </template>
            {{ $t('scan-template.newTemplate') }}
          </Button>
          <Button
            :disabled="!canDeleteSelected"
            :title="deletionProtection"
            danger
            @click="requestDelete"
          >
            <template #icon>
              <Trash2 class="size-4" aria-hidden="true" />
            </template>
            {{ $t('scan-template.deleteTemplate') }}
          </Button>
        </template>
      </div>
      <Button type="link" class="!px-0" @click="emit('showAssets')">
        {{ $t('scan-template.assets') }}
      </Button>
    </div>
    <div class="mb-4 shrink-0">
      <Segmented
        v-model:value="templatePanel"
        :aria-label="'扫码页模板配置'"
        :options="[
          { label: '模板内容', value: 'content' },
          { label: '通用样式', value: 'style' },
        ]"
      />
    </div>

    <Alert
      v-if="templatePanel === 'content' && selected?.review"
      class="mb-4 shrink-0"
      :type="pending ? 'info' : 'warning'"
      :message="
        $t(
          pending
            ? 'scan-template.operationPending'
            : 'scan-template.operationReturned',
          {
            operation: $t(reviewOperations[selected.review.operation]),
          },
        )
      "
      :description="selected.review.reason || undefined"
      show-icon
    />
    <Alert
      v-if="
        templatePanel === 'content' &&
        view === 'draft' &&
        selected?.draft_restored_from_revision_number != null
      "
      class="mb-4 shrink-0"
      type="info"
      :message="
        $t('scan-template.draftRestoredFrom', {
          version: selected.draft_restored_from_revision_number,
        })
      "
      show-icon
    />
    <div v-if="templatePanel === 'content' && viewOptions.length > 1" class="mb-4 shrink-0">
      <Segmented
        :aria-label="$t('scan-template.versionColumn')"
        :disabled="busy"
        :options="viewOptions"
        :value="view"
        @change="selectView"
      />
    </div>
    <div v-if="templatePanel === 'content' && translationTarget" class="mb-3 shrink-0">
      <Segmented
        :aria-label="$t('scan-template.brandDefaultLayout')"
        :options="[
          { label: $t('scan-template.brandDefaultLayout'), value: 'settings' },
          { label: $t('scan-translations.tab'), value: 'translations' },
        ]"
        :value="showTranslations ? 'translations' : 'settings'"
        @change="showTranslations = $event === 'translations'"
      />
    </div>
    <div
      v-if="templatePanel === 'content' && (creating || selected)"
      class="template-layout grid min-w-0 gap-4"
      :class="{ 'template-layout-translations': showTranslations }"
    >
      <Card
        :title="$t(showTranslations ? 'scan-translations.tab' : 'scan-template.brandDefaultLayout')"
        class="template-fields min-w-0"
        size="small"
      >
        <ScanTranslationPanel
          v-if="translationTarget && selected && showTranslations"
          :key="translationTarget.templateId"
          :blocked="dirty"
          :readonly="!canEditLayout || selected.is_active || busy"
          :target="translationTarget"
          :version="selected.version"
          @changed="translationRefresh++"
          @preview="translationLocale = $event"
          @ready="translationLocales = $event"
        />
        <ScanPageLayoutFields
          v-else
          :key="selectedId ?? 'new'"
          v-model="draft"
          :brand-id="brandId"
          :sections="sections"
          :disabled="!canEditLayout || busy"
          use-brand-website
        />
      </Card>
      <Card
        :title="$t('scan-template.livePreview')"
        class="template-preview min-w-0"
        size="small"
      >
        <BrandPageTemplatePreview
          :brand-id="brandId"
          :enabled="visible"
          :selected="selectedPreview"
          :active="activePreview"
          :locales="translationLocales.length ? translationLocales : undefined"
          :selected-locale="translationLocale"
          :revision-key="translationRefresh"
          inline
          @sample="layoutSample = $event"
          @select-locale="translationLocale = $event"
        />
      </Card>
    </div>
    <details
      v-if="templatePanel === 'content' && selected"
      :key="selected.id"
      :open="showHistory"
      class="mt-3 shrink-0 rounded border border-border px-3 py-2"
      @toggle="toggleHistory"
    >
      <summary class="cursor-pointer font-medium">
        {{ $t('scan-template.history') }}
      </summary>
      <div v-if="showHistory" class="mt-2 max-h-[35dvh] overflow-y-auto">
        <BrandPageTemplateHistory
          :brand-id="brandId"
          :approved-revision-id="selected.approved_revision_id"
          :template-id="selected.id"
          :version="selected.version"
          :busy="busy"
          :can-restore="canEdit && !pending"
          @preview="previewRevision"
          @restore="restore"
        />
      </div>
    </details>
    <div
      v-if="templatePanel === 'content' && selected?.review?.can_decide"
      class="sticky bottom-0 z-10 mt-4 flex shrink-0 flex-wrap gap-2 border-t border-border bg-background py-3"
    >
      <Button
        :disabled="busy"
        @click="openDialog({ type: 'return', target: selected })"
      >
        {{ $t('scan-template.return') }}
      </Button>
      <Button
        type="primary"
        :disabled="busy"
        @click="openDialog({ type: 'approve', target: selected })"
      >
        {{ $t('scan-template.approve') }}
      </Button>
    </div>
    <GenericScanStyleEditor v-if="templatePanel === 'style'" :brand="brand" />
  </div>
  <BrandPageTemplatePreview
    v-if="preview"
    :brand-id="brandId"
    :selected="preview"
    :active="
      preview.revisionId === active?.active_revision_id
        ? undefined
        : activePreview
    "
    @close="preview = undefined"
  />
  <Modal
    v-if="dialog"
    :open="true"
    :title="$t(dialogTitles[dialog.type])"
    :ok-text="$t(!administrator && ['submit','activate','delete'].includes(dialog.type) ? 'management-requests.submit' : confirmText[dialog.type])"
    :cancel-text="$t('scan-template.cancel')"
    :confirm-loading="busy"
    :ok-button-props="{
      danger: dialog.type === 'delete' || dialog.type === 'discard',
      disabled:
        impactUnavailable ||
        (dialog.type === 'create' && !name.trim()) ||
        (dialog.type === 'return' && !reason.trim()),
    }"
    :cancel-button-props="{ disabled: busy }"
    :closable="!busy"
    :keyboard="!busy"
    :mask-closable="!busy"
    :z-index="1100"
    centered
    @cancel="closeDialog"
    @ok="confirmDialog"
  >
    <Alert v-if="error" class="mb-3" type="error" :message="error" show-icon />
    <template v-if="dialog.type === 'create'">
      <label for="brand-template-name" class="mb-2 block">{{
        $t('scan-template.templateName')
      }}</label>
      <Input
        id="brand-template-name"
        v-model:value="name"
        :maxlength="80"
        :disabled="busy"
        @press-enter.stop.prevent="confirmDialog"
      />
    </template>
    <template v-else-if="dialog.type === 'submit'">
      <Checkbox v-model:checked="activateOnApproval" :disabled="busy">
        {{ $t('scan-template.enableOnApproval') }}
      </Checkbox>
    </template>
    <p v-else-if="dialog.type === 'activate'">
      {{
        $t('scan-template.enableHint', {
          name: templateName(dialog.target),
          brand: brand.internal_name,
        })
      }}
    </p>
    <p v-else-if="dialog.type === 'delete'">
      {{
        $t('scan-template.deleteHint', { name: templateName(dialog.target) })
      }}
    </p>
    <p v-else-if="dialog.type === 'discard'">
      {{ $t('scan-template.discardHint') }}
    </p>
    <p v-else-if="dialog.type === 'restore'">
      {{
        $t('scan-template.replaceDraftHint', {
          version: dialog.revision.revision_number,
        })
      }}
    </p>
    <template v-else-if="dialog.type === 'approve' || dialog.type === 'return'">
      <p v-if="dialog.target.review">
        {{ templateName(dialog.target) }} ·
        {{ $t(reviewOperations[dialog.target.review.operation]) }}
      </p>
      <Input.TextArea
        v-model:value="reason"
        :aria-label="$t('scan-template.reason')"
        :placeholder="$t('scan-template.reason')"
        :maxlength="500"
        :disabled="busy"
        :rows="3"
      />
    </template>
    <ScanTemplateImpact
      v-if="impactRequest"
      :loading="impact.loading.value"
      :error="impact.error.value"
      :result="impact.data.value"
      @reload="impact.reload"
    />
  </Modal>
</template>

<style scoped>
.template-editor {
  container: brand-template / inline-size;
}

.template-layout {
  grid-template-columns: minmax(0, 1fr);
}

@container brand-template (min-width: 700px) {
  .template-layout {
    grid-template-columns: 360px minmax(0, 1fr);
  }

  .template-layout-translations {
    grid-template-columns: minmax(360px, 1.2fr) minmax(0, 1fr);
  }
}

@media (min-height: 560px) {
  @container brand-template (min-width: 700px) {
    .template-layout {
      min-height: 0;
      flex: 1;
      grid-template-rows: minmax(0, 1fr);
    }

    .template-fields,
    .template-preview {
      display: flex;
      min-height: 0;
      flex-direction: column;
    }

    .template-fields :deep(.ant-card-body) {
      min-height: 0;
      overflow-y: auto;
    }

    .template-preview :deep(.ant-card-body) {
      display: flex;
      min-height: 0;
      flex: 1;
      flex-direction: column;
    }

    .template-preview :deep(.preview-viewport-inline) {
      height: auto;
      min-height: 0;
      max-height: none;
      flex: 1;
    }
  }
}
</style>
