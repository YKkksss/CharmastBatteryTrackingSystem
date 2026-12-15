<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';

import { computed, ref, shallowRef, useTemplateRef } from 'vue';

import { useVbenDrawer } from '@vben/common-ui';
import { Save, SquareCheckBig } from '@vben/icons';

import { Button, TabPane, Tabs } from 'ant-design-vue';

import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import BrandSites from '../../sites/detail.vue';
import BrandPageTemplate from './brand-page-template.vue';
import BrandProfile from './brand-profile.vue';

const emit = defineEmits<{ saved: [brand: BrandWorkspace]; domainsChanged: [id: string] }>();
const { administrator, allows, allowsPage } = useStaffPermissions();
const siteTarget = shallowRef<{ domainId?: string; seo?: boolean }>();
const sites = useTemplateRef('sites');
const profile = useTemplateRef('profile');
const templateEditor = useTemplateRef('templateEditor');
const brand = shallowRef<BrandWorkspace>();
const activeTab = ref('basic');
const refreshing = ref(false);
const canEdit = computed(
  () => brand.value?.status === 'active' && allows('brand.draft.edit'),
);
const isDirty = computed(
  () => profile.value?.isDirty || templateEditor.value?.isDirty === true,
);
const isBusy = computed(
  () =>
    refreshing.value || profile.value?.isBusy || templateEditor.value?.isBusy || sites.value?.isBusy,
);
let trigger: HTMLElement | undefined;
let discarding = false;

const dismiss = useDialogDismiss({
  isBusy: () => isBusy.value === true,
  isDirty: () => isDirty.value,
  async close() {
    discarding = true;
    try {
      await drawerApi.close();
    } finally {
      discarding = false;
    }
  },
});
const [Drawer, drawerApi] = useVbenDrawer({
  onBeforeClose() {
    if (isBusy.value) return false;
    if (discarding || !isDirty.value) return true;
    dismiss();
    return false;
  },
  onClosed() {
    brand.value = undefined;
    if (trigger?.isConnected && trigger.getClientRects().length > 0) {
      trigger.focus({ preventScroll: true });
    }
    trigger = undefined;
  },
});

function open(
  workspace: BrandWorkspace,
  opener?: HTMLElement,
  tab: 'basic' | 'sites' | 'template' = 'basic',
  target?: { domainId?: string; seo?: boolean },
) {
  if (brand.value) return;
  trigger = opener;
  siteTarget.value = target;
  brand.value = workspace;
  activeTab.value = tab;
  drawerApi.open();
}

async function saveProfile(workspace: BrandWorkspace) {
  brand.value = workspace;
  emit('saved', workspace);
  if (!administrator.value) return;
  refreshing.value = true;
  try {
    await profile.value?.reload();
  } finally {
    refreshing.value = false;
  }
}

defineExpose({ open });
</script>

<template>
  <Drawer
    :class="activeTab === 'template' ? 'w-full md:w-[75vw]' : 'w-[1080px]'"
    class="max-w-full"
    placement="right"
    close-icon-placement="right"
    open-auto-focus
    :show-confirm-button="false"
    :z-index="990"
    :cancel-text="$t('catalog.closeDetails')"
    content-class="px-4 py-5 sm:px-6"
    :footer-class="activeTab === 'template' ? 'flex-wrap' : undefined"
    :title="
      brand
        ? $t(canEdit ? 'page.brand.editTitle' : 'page.brand.detailsTitle', {
            name: brand.internal_name,
          })
        : $t('page.brand.details')
    "
  >
    <Tabs
      v-if="brand"
      v-model:active-key="activeTab"
      :class="{ 'brand-template-tabs h-full': activeTab === 'template' }"
      :destroy-inactive-tab-pane="false"
    >
      <TabPane key="basic" :tab="$t('page.brand.basicInfo')" force-render>
        <BrandProfile
          ref="profile"
          :brand="brand"
          :can-edit="canEdit"
          :can-manage="administrator"
          @saved="saveProfile"
        />
      </TabPane>
      <TabPane
        key="template"
        :class="
          activeTab === 'template' ? 'flex h-full min-h-0 flex-col' : undefined
        "
        :tab="$t('page.brand.scanTemplate')"
      >
        <BrandPageTemplate
          ref="templateEditor"
          :brand="brand"
          :visible="activeTab === 'template'"
          @show-assets="activeTab = 'basic'"
        />
      </TabPane>
      <TabPane v-if="allowsPage('page.sites')" key="sites" :tab="$t('sites.title')">
        <BrandSites
          ref="sites"
          :brand="brand"
          :website="profile?.savedWebsite"
          :initial-domain="siteTarget?.domainId"
          :initial-seo="siteTarget?.seo"
          :visible="activeTab === 'sites'"
          @show-profile="activeTab = 'basic'"
          @changed="emit('domainsChanged', brand.id)"
        />
      </TabPane>
    </Tabs>
    <template #prepend-footer>
      <Button
        v-if="activeTab === 'basic' && profile?.canEdit"
        type="primary"
        :disabled="!profile.canSave || !profile.isDirty"
        :loading="profile.saving || refreshing"
        @click="profile.save()"
      >
        <template #icon><Save aria-hidden="true" class="size-4" /></template>
        {{ $t('page.brand.saveBasics') }}
      </Button>
    </template>
    <template #append-footer>
      <template
        v-if="activeTab === 'template' && templateEditor?.canEditLayout"
      >
        <Button
          type="primary"
          :disabled="!templateEditor.canSaveDraft"
          :loading="templateEditor.isBusy"
          @click="templateEditor.save()"
        >
          <template #icon><Save aria-hidden="true" class="size-4" /></template>
          {{ $t('scan-template.save') }}
        </Button>
        <Button
          type="primary"
          class="scan-review-submit"
          :disabled="!templateEditor.canSubmitDraft"
          :loading="templateEditor.isBusy"
          @click="templateEditor.requestDraftReview()"
        >
          <template #icon>
            <SquareCheckBig aria-hidden="true" class="size-4" />
          </template>
          {{ $t(administrator ? 'scan-template.submit' : 'management-requests.submit') }}
        </Button>
      </template>
    </template>
  </Drawer>
</template>

<style scoped src="../../catalog/scan-review-submit.css"></style>

<style scoped>
.brand-template-tabs :deep(.ant-tabs-content-holder) {
  min-height: 0;
}

.brand-template-tabs :deep(.ant-tabs-content) {
  height: 100%;
}
</style>
