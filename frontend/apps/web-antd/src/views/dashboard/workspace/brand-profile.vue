<script lang="ts" setup>
import type {
  BrandLibraryAsset,
  BrandLogoInput,
  BrandProfileDraft,
  BrandSettingsInput,
  BrandWorkspace,
} from '#/api/core/brands';
import type { AuthorizedFileVersion, LibraryFile } from '#/api/core/files';

import {
  computed,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  shallowRef,
  useId,
  useTemplateRef,
} from 'vue';

import {
  ArrowRightLeft,
  CircleHelp,
  ExternalLink,
  ImagePlus,
  RotateCw,
  Trash2,
} from '@vben/icons';
import {
  Alert,
  Button,
  Card,
  Form,
  FormItem,
  Input,
  Modal,
  Skeleton,
  Space,
  Textarea,
  Tooltip,
  Upload,
} from 'ant-design-vue';

import {
  brandLogoUrl,
  createBrandSettingsApi,
  getBrandApi,
  getBrandProfileApi,
  updateBrandProfileApi,
  updateBrandSettingsApi,
  uploadBrandProfileLogo,
} from '#/api/core/brands';
import { externalFileUrl, fileContentUrl, libraryApi } from '#/api/core/files';
import { getApiMessage, getHttpStatus } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import AttachmentLibraryPicker from '#/views/catalog/attachment-library-picker.vue';
import { useCatalogLoad } from '#/views/catalog/catalog-state';
import UploadDialog from '#/views/files/upload-dialog.vue';

const props = defineProps<{
  brand?: BrandWorkspace | undefined;
  canEdit: boolean;
  canManage?: boolean;
}>();
const emit = defineEmits<{ saved: [brand: BrandWorkspace] }>();
const workspace = shallowRef<BrandWorkspace>();
const draft = shallowRef<BrandProfileDraft>();
const fields = reactive({
  code: '',
  description: '',
  internalName: '',
  logoHref: '',
  logoWidth: '',
  officialWebsite: '',
  primaryColor: '',
  publicName: '',
});
const formSection = useTemplateRef('formSection');
const initialFields = ref(fieldSnapshot());
const isNew = computed(() => !props.brand);
const loading = ref(!isNew.value);
const saving = ref(false);
const error = ref('');
const needsReload = ref(false);
const imageFailed = ref(false);
const readingLogo = ref(false);
const { allows, allowsPage } = useStaffPermissions();
const choosingAsset = ref<'favicon' | 'logo'>();
const uploadingAsset = ref<'favicon' | 'logo'>();
type AssetChoice = BrandLibraryAsset & { preview: string };
const libraryLogo = shallowRef<AssetChoice | null>();
const libraryFavicon = shallowRef<AssetChoice | null>();
const assetError = ref('');
const categories = useCatalogLoad(
  computed(() => uploadingAsset.value),
  (_asset, signal) => libraryApi.categories(signal),
);
const logoChange = shallowRef<null | {
  input: BrandLogoInput;
  name: string;
  url: string;
}>();
const logoFormats = [
  { extensions: ['.png'], type: 'image/png' },
  {
    aliases: ['image/jpg', 'image/pjpeg'],
    extensions: ['.jpg', '.jpeg', '.jfif'],
    type: 'image/jpeg',
  },
  { extensions: ['.webp'], type: 'image/webp' },
  { extensions: ['.gif'], type: 'image/gif' },
  { aliases: ['image/x-ms-bmp'], extensions: ['.bmp'], type: 'image/bmp' },
  { extensions: ['.tif', '.tiff'], type: 'image/tiff' },
  { extensions: ['.avif'], type: 'image/avif' },
  {
    aliases: ['image/vnd.microsoft.icon'],
    extensions: ['.ico'],
    type: 'image/x-icon',
  },
  { extensions: ['.svg'], type: 'image/svg+xml' },
] satisfies {
  aliases?: string[];
  extensions: string[];
  type: BrandLogoInput['content_type'];
}[];
const logoAccept = logoFormats
  .flatMap(({ aliases, extensions, type }) => [
    type,
    ...extensions,
    ...(aliases ?? []),
  ])
  .join(',');
const maxLogoSize = 2 * 1024 * 1024;
const colorPattern = /^#[\da-f]{6}$/i;
const fieldId = useId();
const isCharmast = computed(() => fields.code.trim() === 'charmast');
const publicName = computed(() =>
  isCharmast.value ? 'charmast' : fields.publicName.trim(),
);
const canEdit = computed(
  () => props.canEdit && (isNew.value || workspace.value?.status === 'active'),
);
const canSave = computed(
  () =>
    canEdit.value &&
    !loading.value &&
    !saving.value &&
    !needsReload.value &&
    !readingLogo.value,
);
const isDirty = computed(
  () =>
    canEdit.value &&
    (fieldSnapshot() !== initialFields.value ||
      logoChange.value !== undefined ||
      libraryLogo.value !== undefined ||
      libraryFavicon.value !== undefined),
);
const isBusy = computed(() => saving.value || readingLogo.value);
const logoUrl = computed(() => {
  if (logoChange.value !== undefined) return logoChange.value?.url ?? '';
  if (libraryLogo.value !== undefined) return libraryLogo.value?.preview ?? '';
  if (draft.value?.library_logo_preview_url)
    return draft.value.library_logo_preview_url;
  return workspace.value && draft.value?.logo_file_id
    ? brandLogoUrl(workspace.value.id, draft.value.logo_file_id)
    : '';
});
const faviconUrl = computed(() =>
  libraryFavicon.value === undefined
    ? draft.value?.library_favicon_preview_url
    : libraryFavicon.value?.preview,
);
const assetPickerOpen = computed({
  get: () => Boolean(choosingAsset.value),
  set: (open) => {
    if (!open) choosingAsset.value = undefined;
  },
});
const assetUploadOpen = computed({
  get: () => Boolean(uploadingAsset.value),
  set: (open) => {
    if (!open) uploadingAsset.value = undefined;
  },
});
let readController: AbortController | undefined;
let logoReader: FileReader | undefined;
let pendingCreate: { key: string; payload: string } | undefined;

onMounted(reload);
onBeforeUnmount(() => {
  readController?.abort();
  logoReader?.abort();
});

function fieldSnapshot() {
  return JSON.stringify(Object.values(fields).map((value) => value.trim()));
}

function focusForm() {
  const section = formSection.value;
  if (!section || section.contains(document.activeElement)) return;
  const input = section.querySelector<HTMLInputElement>(
    'input:not([disabled]):not([type="file"])',
  );
  (input ?? section).focus({ preventScroll: true });
}

async function reload() {
  if (!props.brand) return;
  const { id } = props.brand;
  readController?.abort();
  const controller = new AbortController();
  readController = controller;
  error.value = '';
  loading.value = true;
  try {
    const [brand, profile] = await Promise.all([
      getBrandApi(id, controller.signal),
      getBrandProfileApi(id, controller.signal),
    ]);
    if (controller.signal.aborted) return;
    workspace.value = brand;
    draft.value = profile;
    Object.assign(fields, {
      code: brand.code,
      description: brand.description ?? '',
      internalName: brand.internal_name,
      logoHref: profile.logo_href ?? '',
      logoWidth: profile.logo_width ? String(profile.logo_width) : '',
      officialWebsite: profile.official_website_url ?? '',
      primaryColor: profile.primary_color ?? '',
      publicName: profile.public_name ?? '',
    });
    initialFields.value = fieldSnapshot();
    logoChange.value = undefined;
    libraryLogo.value = undefined;
    libraryFavicon.value = undefined;
    imageFailed.value = false;
    needsReload.value = false;
  } catch (reason) {
    if (controller.signal.aborted) return;
    needsReload.value = true;
    error.value = getApiMessage(reason, $t('page.brand.loadFailed'));
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}

async function save() {
  if (!canSave.value) return;
  const code = fields.code.trim();
  const website = fields.officialWebsite.trim();
  const primaryColor = fields.primaryColor.trim();
  const internalName = fields.internalName.trim();
  const width = fields.logoWidth.trim() ? Number(fields.logoWidth) : null;
  const href = fields.logoHref.trim() ? externalFileUrl(fields.logoHref) : null;
  if (!publicName.value) {
    error.value = $t('page.brand.publicNameRequired');
    return;
  }
  if (isNew.value && !/^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/.test(code)) {
    error.value = $t('page.brand.codeRule');
    return;
  }
  if (website && !/^https:\/\/[^\s]+$/i.test(website)) {
    error.value = $t('page.brand.websiteRule');
    return;
  }
  if (primaryColor && !colorPattern.test(primaryColor)) {
    error.value = $t('page.brand.colorRule');
    return;
  }
  if (
    width !== null &&
    (!Number.isInteger(width) || width < 40 || width > 240)
  ) {
    error.value = $t('files.logoWidthRange');
    return;
  }
  if (href === undefined) {
    error.value = $t('files.invalidExternalLink');
    return;
  }

  const values: BrandSettingsInput = {
    description: fields.description.trim() || null,
    ...(internalName ? { internal_name: internalName } : {}),
    ...(logoChange.value ? { logo: logoChange.value.input } : {}),
    profile: {
      public_name: publicName.value,
      official_website_url: website || null,
      primary_color: primaryColor || null,
      ...(logoChange.value === null ? { logo_file_id: null } : {}),
      ...(libraryLogo.value === undefined
        ? {}
        : { library_logo: assetReference(libraryLogo.value) }),
      ...(libraryFavicon.value === undefined
        ? {}
        : { library_favicon: assetReference(libraryFavicon.value) }),
      ...(width !== (draft.value?.logo_width ?? null)
        ? { logo_width: width }
        : {}),
      ...(href !== (draft.value?.logo_href ?? null) ? { logo_href: href } : {}),
    },
  };
  saving.value = true;
  error.value = '';
  let updated: BrandWorkspace;
  try {
    if (workspace.value && draft.value) {
      const current = workspace.value;
      if (props.canManage) {
        updated = await updateBrandSettingsApi(current.id, {
          ...values,
          profile_version: draft.value.version,
          workspace_version: current.version,
        });
      } else {
        if (logoChange.value) {
          draft.value = await uploadBrandProfileLogo(
            current.id,
            logoChange.value.input,
            draft.value.version,
          );
          logoChange.value = undefined;
        }
        const saved = await updateBrandProfileApi(
          current.id,
          values.profile,
          draft.value.version,
        );
        draft.value = saved;
        logoChange.value = undefined;
        libraryLogo.value = undefined;
        libraryFavicon.value = undefined;
        initialFields.value = fieldSnapshot();
        updated = { ...current, draft_logo_file_id: saved.logo_file_id };
      }
    } else {
      const input = { ...values, code };
      const payload = JSON.stringify(input);
      if (pendingCreate?.payload !== payload) {
        pendingCreate = { key: crypto.randomUUID(), payload };
      }
      updated = await createBrandSettingsApi(input, pendingCreate.key);
    }
  } catch (reason) {
    needsReload.value = getHttpStatus(reason) === 412;
    error.value = needsReload.value
      ? $t('page.brand.stale')
      : getApiMessage(reason, $t('page.brand.saveFailed'));
    return;
  } finally {
    saving.value = false;
  }
  emit('saved', updated);
}

function selectLogo(file: File) {
  const name = file.name.toLowerCase();
  const format =
    logoFormats.find(
      ({ aliases, type }) => type === file.type || aliases?.includes(file.type),
    ) ??
    logoFormats.find(({ extensions }) =>
      extensions.some((ext) => name.endsWith(ext)),
    );
  if (!format || file.size === 0 || file.size > maxLogoSize) {
    error.value = $t('page.brand.logoRule');
    return false;
  }
  if (!canSave.value) return false;
  const reader = new FileReader();
  logoReader = reader;
  error.value = '';
  readingLogo.value = true;
  reader.addEventListener('load', () => {
    if (typeof reader.result !== 'string') return;
    const data = reader.result.slice(reader.result.indexOf(',') + 1);
    logoChange.value = {
      input: { content_type: format.type, data },
      name: file.name,
      url: `data:${format.type};base64,${data}`,
    };
    libraryLogo.value = undefined;
    imageFailed.value = false;
  });
  reader.addEventListener('error', () => {
    error.value = $t('page.brand.logoFailed');
  });
  reader.addEventListener('loadend', () => {
    readingLogo.value = false;
    logoReader = undefined;
  });
  reader.readAsDataURL(file);
  return false;
}

function removeLogo() {
  logoChange.value = draft.value?.logo_file_id ? null : undefined;
  libraryLogo.value = draft.value?.library_logo ? null : undefined;
  imageFailed.value = false;
}

function assetReference(choice: AssetChoice | null): BrandLibraryAsset | null {
  return choice
    ? { file_version_id: choice.file_version_id, grant_id: choice.grant_id }
    : null;
}

function openAssetPicker(kind: 'favicon' | 'logo') {
  assetError.value = '';
  choosingAsset.value = kind;
}

function openAssetUpload(kind: 'favicon' | 'logo') {
  uploadingAsset.value = kind;
}

function selectAsset(file: LibraryFile, version: AuthorizedFileVersion) {
  if (!canSave.value || !choosingAsset.value) return;
  if (!version.media_type.startsWith('image/')) {
    assetError.value = $t('files.brandAssetImage');
    return;
  }
  const choice = {
    file_version_id: version.id,
    grant_id: version.grant_id,
    preview: fileContentUrl(file.id, version.id),
  };
  if (choosingAsset.value === 'logo') {
    logoChange.value = undefined;
    libraryLogo.value = choice;
    imageFailed.value = false;
  } else {
    libraryFavicon.value = choice;
  }
  choosingAsset.value = undefined;
}

function assetUploaded() {
  const kind = uploadingAsset.value;
  if (!kind) return;
  uploadingAsset.value = undefined;
  openAssetPicker(kind);
}

defineExpose({
  canEdit,
  canSave,
  focusForm,
  isBusy,
  isDirty,
  reload,
  save,
  saving,
});
</script>

<template>
  <section ref="formSection" :aria-busy="loading" tabindex="-1">
    <Alert v-if="error" class="mb-4" :message="error" show-icon type="error">
      <template v-if="needsReload" #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4"
          /></template>
          {{ $t('page.brand.reload') }}
        </Button>
      </template>
    </Alert>
    <Skeleton v-if="loading && !workspace" active :paragraph="{ rows: 5 }" />
    <Form
      v-else-if="isNew || workspace"
      class="grid gap-4"
      :disabled="loading || saving || needsReload"
      layout="vertical"
      @finish="save"
    >
      <Card class="dialog-form-section dialog-form-fields" size="small">
        <template #title>
          <span class="inline-flex items-center gap-1.5">
            {{ $t('page.brand.externalSection') }}
            <Tooltip
              :title="$t('page.brand.externalSectionHelp')"
              :trigger="['hover', 'focus']"
            >
              <button
                type="button"
                :aria-label="
                  $t('page.brand.sectionHelp', {
                    section: $t('page.brand.externalSection'),
                  })
                "
                class="inline-flex size-6 items-center justify-center rounded text-muted-foreground hover:text-primary focus-visible:outline-2 focus-visible:outline-primary"
              >
                <CircleHelp aria-hidden="true" class="size-4" />
              </button>
            </Tooltip>
          </span>
        </template>
        <div
          class="grid gap-x-6 gap-y-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,0.8fr)]"
        >
          <div class="min-w-0">
            <FormItem
              :html-for="fieldId + '-public'"
              :label="$t('page.brand.publicName')"
              :required="canEdit"
            >
              <Input
                v-if="canEdit && !isCharmast"
                :id="fieldId + '-public'"
                v-model:value="fields.publicName"
                :maxlength="120"
              />
              <ReadonlyValue
                v-else
                :id="fieldId + '-public'"
                :label="$t('page.brand.publicName')"
                :value="publicName"
              />
            </FormItem>
            <FormItem
              :extra="$t('page.brand.officialWebsiteHelp')"
              :html-for="fieldId + '-website'"
              :label="$t('page.brand.officialWebsite')"
            >
              <div class="flex min-w-0 items-center gap-2">
                <Input
                  v-if="canEdit"
                  :id="fieldId + '-website'"
                  v-model:value="fields.officialWebsite"
                  :maxlength="2048"
                />
                <ReadonlyValue
                  v-else
                  :id="fieldId + '-website'"
                  :label="$t('page.brand.officialWebsite')"
                  :value="fields.officialWebsite"
                />
                <Button
                  v-if="
                    draft?.official_website_url &&
                    fields.officialWebsite === draft.official_website_url
                  "
                  :aria-label="$t('page.brand.officialWebsite')"
                  :href="draft.official_website_url"
                  rel="noopener noreferrer"
                  target="_blank"
                  class="shrink-0"
                >
                  <template #icon
                    ><ExternalLink aria-hidden="true" class="size-4"
                  /></template>
                </Button>
              </div>
            </FormItem>
            <FormItem
              v-if="!isNew"
              :extra="$t('page.brand.subdomainHelp')"
              :html-for="fieldId + '-subdomain'"
              :label="$t('page.brand.subdomain')"
            >
              <Input
                :id="fieldId + '-subdomain'"
                :placeholder="$t('page.brand.notConfigured')"
                :value="workspace?.planned_domain ?? ''"
                readonly
              />
            </FormItem>
            <FormItem
              :html-for="fieldId + '-color'"
              :label="$t('page.brand.color')"
            >
              <div class="flex min-w-0 items-center gap-2">
                <span
                  v-if="colorPattern.test(fields.primaryColor)"
                  aria-hidden="true"
                  class="size-5 shrink-0 rounded border"
                  :style="{ backgroundColor: fields.primaryColor }"
                ></span>
                <Input
                  v-if="canEdit"
                  :id="fieldId + '-color'"
                  v-model:value="fields.primaryColor"
                  :maxlength="7"
                  placeholder="#46BDCB"
                />
                <ReadonlyValue
                  v-else
                  :id="fieldId + '-color'"
                  :label="$t('page.brand.color')"
                  :value="fields.primaryColor"
                />
              </div>
            </FormItem>
          </div>
          <div class="min-w-0">
            <div class="mb-2 text-sm text-muted-foreground">
              {{ $t('page.brand.logo') }}
            </div>
            <div
              class="grid min-h-32 place-items-center rounded-lg border border-dashed bg-muted/30 px-4 py-5"
            >
              <img
                v-if="logoUrl && !imageFailed"
                :alt="$t('page.brand.logo')"
                class="max-h-24 max-w-full object-contain"
                :src="logoUrl"
                @error="imageFailed = true"
              />
              <div
                v-else
                class="flex min-w-0 flex-col items-center gap-2 text-center text-sm text-muted-foreground"
              >
                <ImagePlus aria-hidden="true" class="size-6" />
                <template v-if="logoChange">
                  <span class="break-all">{{ logoChange.name }}</span>
                  <span>{{ $t('page.brand.logoPreviewAfterSave') }}</span>
                </template>
                <template v-else>
                  {{
                    $t(
                      logoUrl
                        ? 'page.brand.logoFailed'
                        : 'page.brand.notConfigured',
                    )
                  }}
                </template>
              </div>
            </div>
            <Space v-if="canEdit" class="mt-3" wrap>
              <Button
                v-if="workspace && allowsPage('page.files')"
                :disabled="!canSave"
                @click="openAssetPicker('logo')"
              >
                {{ $t('files.chooseLibraryImage') }}
              </Button>
              <Button
                v-if="workspace && allows('file.upload')"
                :disabled="!canSave"
                @click="openAssetUpload('logo')"
              >
                {{ $t('files.uploadLibraryImage') }}
              </Button>
              <Upload
                :accept="logoAccept"
                :before-upload="selectLogo"
                :disabled="!canSave"
                :show-upload-list="false"
              >
                <Button :disabled="!canSave" :loading="readingLogo"
                  ><template #icon
                    ><ArrowRightLeft aria-hidden="true" class="size-4"
                  /></template>
                  {{
                    $t(
                      logoUrl
                        ? 'page.brand.replaceLogo'
                        : 'page.brand.uploadLogo',
                    )
                  }}
                </Button>
              </Upload>
              <Button
                v-if="logoUrl"
                danger
                :disabled="!canSave"
                type="text"
                @click="removeLogo"
                ><template #icon
                  ><Trash2 aria-hidden="true" class="size-4"
                /></template>
                {{ $t('page.brand.removeLogo') }}
              </Button>
            </Space>
            <p v-if="canEdit" class="mb-0 mt-2 text-xs text-muted-foreground">
              {{ $t('page.brand.logoRule') }}
            </p>
            <div v-if="workspace" class="mt-4 grid gap-3">
              <FormItem :label="$t('files.logoWidth')">
                <Input
                  v-model:value="fields.logoWidth"
                  :readonly="!canEdit"
                  placeholder="120"
                  inputmode="numeric"
                  :maxlength="3"
                />
              </FormItem>
              <FormItem :label="$t('files.logoLink')">
                <Input
                  v-model:value="fields.logoHref"
                  :readonly="!canEdit"
                  :maxlength="2048"
                />
              </FormItem>
              <div class="flex flex-wrap items-center gap-2">
                <span class="text-sm">{{ $t('files.favicon') }}</span>
                <img
                  v-if="faviconUrl"
                  :src="faviconUrl"
                  :alt="$t('files.favicon')"
                  class="size-8 object-contain"
                />
                <Button
                  v-if="canEdit && allowsPage('page.files')"
                  size="small"
                  :disabled="!canSave"
                  @click="openAssetPicker('favicon')"
                  >{{ $t('files.chooseLibraryImage') }}</Button
                >
                <Button
                  v-if="canEdit && allows('file.upload')"
                  size="small"
                  :disabled="!canSave"
                  @click="openAssetUpload('favicon')"
                  >{{ $t('files.uploadLibraryImage') }}</Button
                >
                <Button
                  v-if="canEdit && faviconUrl"
                  size="small"
                  type="text"
                  danger
                  :disabled="!canSave"
                  @click="
                    libraryFavicon = draft?.library_favicon ? null : undefined
                  "
                  >{{ $t('files.remove') }}</Button
                >
              </div>
            </div>
          </div>
        </div>
      </Card>

      <Card class="dialog-form-section dialog-form-fields" size="small">
        <template #title>
          <span class="inline-flex items-center gap-1.5">
            {{ $t('page.brand.internalSection') }}
            <Tooltip
              :title="$t('page.brand.internalSectionHelp')"
              :trigger="['hover', 'focus']"
            >
              <button
                type="button"
                :aria-label="
                  $t('page.brand.sectionHelp', {
                    section: $t('page.brand.internalSection'),
                  })
                "
                class="inline-flex size-6 items-center justify-center rounded text-muted-foreground hover:text-primary focus-visible:outline-2 focus-visible:outline-primary"
              >
                <CircleHelp aria-hidden="true" class="size-4" />
              </button>
            </Tooltip>
          </span>
        </template>
        <div class="grid gap-x-5 sm:grid-cols-2">
          <FormItem
            :extra="isNew ? $t('page.brand.codeRule') : undefined"
            :html-for="fieldId + '-code'"
            :label="$t('page.brand.code')"
            :required="isNew"
          >
            <Input
              v-if="isNew"
              :id="fieldId + '-code'"
              v-model:value="fields.code"
              :maxlength="64"
            />
            <ReadonlyValue
              v-else
              :id="fieldId + '-code'"
              :label="$t('page.brand.code')"
              :value="fields.code"
            />
          </FormItem>
          <FormItem
            :extra="isNew ? $t('page.brand.initialInternalName') : undefined"
            :html-for="fieldId + '-internal'"
            :label="$t('page.brand.internalDisplayName')"
          >
            <Input
              v-if="canEdit && canManage"
              :id="fieldId + '-internal'"
              v-model:value="fields.internalName"
              :maxlength="120"
              :placeholder="workspace?.internal_name ?? publicName"
            />
            <ReadonlyValue
              v-else
              :id="fieldId + '-internal'"
              :label="$t('page.brand.internalDisplayName')"
              :value="fields.internalName"
            />
          </FormItem>
          <FormItem
            class="sm:col-span-2"
            :html-for="fieldId + '-description'"
            :label="$t('page.brand.description')"
          >
            <Textarea
              v-if="canEdit && canManage"
              :id="fieldId + '-description'"
              v-model:value="fields.description"
              :maxlength="2000"
              :rows="2"
            />
            <ReadonlyValue
              v-else
              :id="fieldId + '-description'"
              :label="$t('page.brand.description')"
              :value="fields.description"
            />
          </FormItem>
        </div>
      </Card>
    </Form>
    <Modal
      v-if="workspace"
      v-model:open="assetPickerOpen"
      :title="$t('files.chooseLibraryImage')"
      :footer="null"
      :z-index="1150"
      width="min(960px, calc(100vw - 32px))"
      centered
      destroy-on-close
    >
      <Alert
        v-if="assetError"
        :message="assetError"
        type="warning"
        show-icon
        class="mb-3"
      />
      <AttachmentLibraryPicker
        :brand-id="workspace.id"
        :disabled="!canSave"
        @select="selectAsset"
      />
    </Modal>
    <UploadDialog
      v-if="workspace && allows('file.upload')"
      v-model:open="assetUploadOpen"
      :z-index="1160"
      :brands="[{ label: workspace.internal_name, value: workspace.id }]"
      :categories="categories.data.value?.items ?? []"
      :initial-brand="workspace.id"
      image-only
      @saved="assetUploaded"
    />
  </section>
</template>
