<script lang="ts" setup>
import type { SiteBinding, SiteDetail, SitePlatform } from '#/api/core/sites';

import { computed, ref, watch } from 'vue';

import { Alert, Form, FormItem, Input, Modal, Select } from 'ant-design-vue';

import { managementRequestsApi } from '#/api/core/management-requests';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { sitesApi } from '#/api/core/sites';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { platformOptions } from './site-display';

const props = defineProps<{
  brandId: string;
  brandName: string;
  website: string;
  legacy: boolean;
  open: boolean;
  site?: SiteDetail;
  switching?: boolean;
}>();
const { administrator } = useStaffPermissions();
const reasonText = ref('');
const emit = defineEmits<{ requested: []; close: []; saved: [site: SiteBinding] }>();
const domain = ref('');
const selectedPlatform = ref<SitePlatform>();
const requestKey = ref('');
const submitting = ref(false);
const error = ref('');
const platforms = computed(platformOptions);

watch(
  () => props.open,
  (open) => {
    if (!open) return;
    domain.value = props.site?.host ?? '';
    reasonText.value = '';
    selectedPlatform.value = props.site?.platform ?? undefined;
    requestKey.value = crypto.randomUUID();
    error.value = '';
  },
  { immediate: true },
);

async function save() {
  if (submitting.value) return;
  const brand = props.brandId;
  const platform = selectedPlatform.value;
  const host = domain.value.trim();
  const official_site_url = props.website.trim();
  if (!brand || !host || (!props.switching && (!platform || !official_site_url)) || (!administrator.value && !reasonText.value.trim())) {
    error.value = $t('sites.fillRequired');
    return;
  }
  if (!props.site && /(?:^|\.)(?:test|example|invalid|localhost|local|internal|example\.(?:com|net|org))\.?$/i.test(host)) {
    error.value = $t('sites.reservedHost');
    return;
  }
  submitting.value = true;
  error.value = '';
  try {
    if (!administrator.value) {
      const binding: Record<string, boolean | string> = props.switching
        ? { active_for_new_routes: !props.site?.active_for_new_routes }
        : { official_site_url, platform: platform!, ...(props.site ? {} : { host }) };
      await managementRequestsApi.create({
        request_type: 'domain_change', brand_id: brand, target_label: host, binding,
        target_kind: props.site ? 'domain_update' : 'domain_create',
        target_id: props.site?.id, target_version: props.site?.version,
        proposed_description: $t(props.site ? 'sites.edit' : 'sites.add'), reason: reasonText.value.trim(),
      }, requestKey.value);
      emit('requested');
      return;
    }
    if (!platform || props.switching) return;
    const values = { official_site_url, platform };
    emit(
      'saved',
      props.site
        ? await sitesApi.update(props.site, values)
        : await sitesApi.create(brand, { ...values, host }, requestKey.value),
    );
  } catch (reason) {
    error.value = getApiMessage(reason, $t('sites.saveFailed'));
  } finally {
    submitting.value = false;
  }
}
defineExpose({ submitting });
</script>

<template>
  <Modal
    :open="open"
    :title="$t(switching ? (site?.active_for_new_routes ? 'sites.pause' : 'sites.enable') : site ? 'sites.edit' : 'sites.add')"
    :ok-text="$t(!administrator ? 'management-requests.submit' : site ? 'sites.save' : 'sites.savePending')"
    :cancel-text="$t('sites.cancel')"
    :confirm-loading="submitting"
    :closable="!submitting"
    :mask-closable="false"
    :keyboard="!submitting"
    centered
    @ok="save"
    @cancel="!submitting && emit('close')"
  >
    <Alert v-if="error" :message="error" class="mb-4" type="error" show-icon />
    <Form layout="vertical" :disabled="submitting" @finish="save">
      <FormItem :label="$t('sites.brand')" required>
        <Input :value="brandName" disabled />
      </FormItem>
      <FormItem :label="$t('sites.host')" required>
        <Input
          v-model:value="domain"
          :disabled="Boolean(site)"
          :aria-label="$t('sites.host')"
          :maxlength="254"
          placeholder="service.example.com"
        />
      </FormItem>
      <FormItem :label="$t('sites.officialSite')" required>
        <Input :value="website" :aria-label="$t('sites.officialSite')" readonly />
        <div class="mt-1 text-xs text-muted-foreground">
          {{ $t(legacy ? 'sites.legacyWebsite' : 'sites.websiteSource') }}
        </div>
      </FormItem>
      <FormItem v-if="!switching" :label="$t('sites.platform')" required>
        <Select
          v-model:value="selectedPlatform"
          :options="platforms"
          :aria-label="$t('sites.platform')"
        />
      </FormItem>
      <Alert v-if="switching" :message="$t(site?.active_for_new_routes ? 'sites.confirmPause' : 'sites.confirmEnable')" type="info" class="mb-3" />
      <FormItem v-if="!administrator" :label="$t('management-requests.reason')" required>
        <Input.TextArea v-model:value="reasonText" :rows="3" :maxlength="2000" />
      </FormItem>
    </Form>
    <Alert v-if="!site" :message="$t('sites.hostPermanent')" type="info" show-icon />
  </Modal>
</template>
