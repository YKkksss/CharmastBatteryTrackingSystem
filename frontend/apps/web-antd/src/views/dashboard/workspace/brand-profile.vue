<script lang="ts" setup>
import type { BrandProfileDraft, BrandWorkspace } from '#/api/core/brands';

import {
  computed,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  shallowRef,
} from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { ExternalLink, ImagePlus, Link2, Palette, Settings } from '@vben/icons';

import {
  Alert,
  Button,
  Descriptions,
  DescriptionsItem,
  Form,
  FormItem,
  Input,
  message,
  Popconfirm,
  Skeleton,
  Space,
  Upload,
} from 'ant-design-vue';

import {
  brandLogoUrl,
  getBrandProfileApi,
  updateBrandProfileApi,
  uploadBrandLogoApi,
} from '#/api/core/brands';
import { getApiMessage, getHttpStatus } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { $t } from '#/locales';

const props = defineProps<{ brand: BrandWorkspace; canEdit: boolean }>();
const draft = shallowRef<BrandProfileDraft>();
const fields = reactive({
  officialWebsite: '',
  primaryColor: '',
  publicName: '',
});
const loading = ref(true);
const saving = ref(false);
const error = ref('');
const needsReload = ref(false);
const imageFailed = ref(false);
const editorOpen = ref(false);
const logoTypes = ['image/png', 'image/jpeg', 'image/webp'];
const maxLogoSize = 2 * 1024 * 1024;
const logoUrl = computed(() =>
  draft.value?.logo_file_id
    ? brandLogoUrl(props.brand.id, draft.value.logo_file_id)
    : '',
);
const isCharmast = computed(() => props.brand.code === 'charmast');
let readController: AbortController | undefined;

const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onConfirm: saveProfile,
  onOpenChange(open) {
    editorOpen.value = open;
  },
});

onMounted(reload);
onBeforeUnmount(() => readController?.abort());

function fillFields(value: BrandProfileDraft) {
  fields.publicName = value.public_name ?? '';
  fields.officialWebsite = value.official_website_url ?? '';
  fields.primaryColor = value.primary_color ?? '';
}

async function reload() {
  readController?.abort();
  const controller = new AbortController();
  readController = controller;
  loading.value = true;
  error.value = '';
  try {
    const result = await getBrandProfileApi(props.brand.id, controller.signal);
    if (controller.signal.aborted) return;
    draft.value = result;
    fillFields(result);
    needsReload.value = false;
    imageFailed.value = false;
  } catch (reason) {
    if (controller.signal.aborted) return;
    needsReload.value = true;
    error.value = getApiMessage(reason, $t('page.brand.loadFailed'));
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}

function openEditor() {
  if (!draft.value) return;
  fillFields(draft.value);
  error.value = '';
  modalApi.open();
}

async function saveChange(
  action: (version: number) => Promise<BrandProfileDraft>,
) {
  if (
    !draft.value ||
    saving.value ||
    loading.value ||
    needsReload.value ||
    !props.canEdit
  )
    return false;
  saving.value = true;
  error.value = '';
  try {
    draft.value = await action(draft.value.version);
    imageFailed.value = false;
    message.success($t('page.brand.saved'));
    return true;
  } catch (reason) {
    needsReload.value = getHttpStatus(reason) === 412;
    error.value = needsReload.value
      ? $t('page.brand.stale')
      : getApiMessage(reason, $t('page.brand.saveFailed'));
    return false;
  } finally {
    saving.value = false;
  }
}

async function saveProfile() {
  const primaryColor = fields.primaryColor.trim();
  const officialWebsite = fields.officialWebsite.trim();
  if (primaryColor && !/^#[\da-f]{6}$/i.test(primaryColor)) {
    error.value = $t('page.brand.colorRule');
    return;
  }
  if (officialWebsite && !/^https:\/\/[^\s]+$/i.test(officialWebsite)) {
    error.value = $t('page.brand.websiteRule');
    return;
  }
  const saved = await saveChange((version) =>
    updateBrandProfileApi(
      props.brand.id,
      {
        official_website_url: officialWebsite || null,
        primary_color: primaryColor || null,
        public_name: isCharmast.value
          ? 'charmast'
          : fields.publicName.trim() || null,
      },
      version,
    ),
  );
  if (saved) modalApi.close();
}

function selectLogo(file: File) {
  if (
    !logoTypes.includes(file.type) ||
    file.size === 0 ||
    file.size > maxLogoSize
  ) {
    error.value = $t('page.brand.logoRule');
    return false;
  }
  void saveChange((version) =>
    uploadBrandLogoApi(props.brand.id, file, version),
  );
  return false;
}

function removeLogo() {
  return saveChange((version) =>
    updateBrandProfileApi(props.brand.id, { logo_file_id: null }, version),
  );
}

defineExpose({ canClose: () => !saving.value && !editorOpen.value });
</script>

<template>
  <section :aria-busy="loading">
    <Alert
      v-if="error && !editorOpen"
      class="mb-4"
      :message="error"
      show-icon
      type="error"
    >
      <template v-if="needsReload" #action>
        <Button size="small" @click="reload">{{
          $t('page.brand.reload')
        }}</Button>
      </template>
    </Alert>
    <Skeleton v-if="loading && !draft" active :paragraph="{ rows: 3 }" />
    <div
      v-else-if="draft"
      class="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,0.8fr)]"
    >
      <div class="min-w-0">
        <Descriptions :column="1" :colon="false" layout="vertical" size="small">
          <DescriptionsItem :label="$t('page.brand.publicName')">
            <ReadonlyValue
              :label="$t('page.brand.publicName')"
              :value="draft.public_name ?? $t('page.brand.notConfigured')"
            />
          </DescriptionsItem>
          <DescriptionsItem :label="$t('page.brand.officialWebsite')">
            <div class="flex w-full min-w-0 items-center gap-2">
              <ReadonlyValue
                :label="$t('page.brand.officialWebsite')"
                :value="
                  draft.official_website_url ?? $t('page.brand.notConfigured')
                "
              />
              <Button
                v-if="draft.official_website_url"
                :aria-label="$t('page.brand.officialWebsite')"
                :title="$t('page.brand.officialWebsite')"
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
          </DescriptionsItem>
          <DescriptionsItem :label="$t('page.brand.color')">
            <div class="flex w-full min-w-0 items-center gap-2">
              <span
                v-if="draft.primary_color"
                aria-hidden="true"
                class="size-5 shrink-0 rounded border"
                :style="{ backgroundColor: draft.primary_color }"
              ></span>
              <ReadonlyValue
                :label="$t('page.brand.color')"
                :value="draft.primary_color ?? $t('page.brand.notConfigured')"
              />
            </div>
          </DescriptionsItem>
        </Descriptions>
        <Button
          v-if="props.canEdit"
          class="mt-4"
          :disabled="loading || saving || needsReload"
          @click="openEditor"
        >
          <template #icon><Settings class="size-4" /></template>
          {{ $t('page.brand.editProfile') }}
        </Button>
      </div>
      <div class="min-w-0">
        <div class="text-muted-foreground mb-2 text-sm">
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
            class="text-muted-foreground flex flex-col items-center gap-2 text-sm"
          >
            <ImagePlus aria-hidden="true" class="size-6" />
            <span>{{
              $t(logoUrl ? 'page.brand.logoFailed' : 'page.brand.notConfigured')
            }}</span>
          </div>
        </div>
        <Space v-if="props.canEdit" class="mt-3" wrap>
          <Upload
            :accept="logoTypes.join(',')"
            :before-upload="selectLogo"
            :disabled="saving || loading || needsReload"
            :show-upload-list="false"
          >
            <Button
              :disabled="saving || loading || needsReload"
              :loading="saving && !editorOpen"
            >
              {{
                $t(logoUrl ? 'page.brand.replaceLogo' : 'page.brand.uploadLogo')
              }}
            </Button>
          </Upload>
          <Popconfirm
            v-if="logoUrl"
            :disabled="saving || loading || needsReload"
            :title="$t('page.brand.removeLogoConfirm')"
            @confirm="removeLogo"
          >
            <Button
              danger
              :disabled="saving || loading || needsReload"
              type="text"
            >
              {{ $t('page.brand.removeLogo') }}
            </Button>
          </Popconfirm>
        </Space>
      </div>
    </div>
  </section>
  <Modal
    class="w-[640px]"
    animation-type="scale"
    centered
    open-auto-focus
    :fullscreen-button="false"
    :z-index="1000"
    :confirm-text="$t('page.brand.save')"
    content-class="px-5 py-5 sm:px-6"
    :loading="loading"
    :show-confirm-button="!loading && !needsReload"
    :submitting="saving"
    :title="$t('page.brand.editProfile')"
  >
    <Alert v-if="error" class="mb-4" :message="error" show-icon type="error">
      <template v-if="needsReload" #action>
        <Button size="small" @click="reload">{{
          $t('page.brand.reload')
        }}</Button>
      </template>
    </Alert>
    <Form
      :disabled="loading || saving || needsReload"
      class="dialog-form-fields"
      layout="vertical"
      @finish="saveProfile"
    >
      <FormItem
        html-for="brand-profile-name"
        :label="$t('page.brand.publicName')"
      >
        <Input
          id="brand-profile-name"
          v-model:value="fields.publicName"
          :maxlength="120"
          :readonly="isCharmast"
        />
      </FormItem>
      <FormItem
        html-for="brand-profile-site"
        :label="$t('page.brand.officialWebsite')"
      >
        <Input
          id="brand-profile-site"
          v-model:value="fields.officialWebsite"
          :maxlength="2048"
        >
          <template #prefix>
            <Link2 aria-hidden="true" class="text-muted-foreground size-4" />
          </template>
        </Input>
      </FormItem>
      <FormItem html-for="brand-profile-color" :label="$t('page.brand.color')">
        <Input
          id="brand-profile-color"
          v-model:value="fields.primaryColor"
          :maxlength="7"
          placeholder="#46BDCB"
        >
          <template #prefix>
            <span
              v-if="/^#[\da-f]{6}$/i.test(fields.primaryColor)"
              aria-hidden="true"
              class="size-4 rounded-sm border"
              :style="{ backgroundColor: fields.primaryColor }"
            ></span>
            <Palette
              v-else
              aria-hidden="true"
              class="text-muted-foreground size-4"
            />
          </template>
        </Input>
      </FormItem>
    </Form>
  </Modal>
</template>
