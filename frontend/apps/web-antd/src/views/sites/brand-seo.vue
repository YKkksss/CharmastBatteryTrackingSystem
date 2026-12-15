<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type { BrandSeo } from '#/api/core/brand-seo';

import { computed, reactive, ref, shallowRef } from 'vue';

import { BookOpenText, RotateCw, SquarePen } from '@vben/icons';

import {
  Alert, Button, Descriptions, DescriptionsItem, Form, FormItem, Modal, Select,
  Skeleton, Table, Tag, Textarea,
} from 'ant-design-vue';

import { brandSeoApi, verificationStatuses } from '#/api/core/brand-seo';
import { getApiMessage } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { displayTime, useCatalogLoad } from '../catalog/catalog-state';

const props = defineProps<{ brandId: string }>();
const { administrator } = useStaffPermissions();
const { data: settings, error, loading, reload } = useCatalogLoad(
  computed(() => props.brandId),
  brandSeoApi.read,
);
const pageTypes = ['scan', 'root', 'staff', 'examples', 'support'] as const;
type PageType = (typeof pageTypes)[number];
const filter = ref<PageType>();
const pageTypeOptions = computed(() => pageTypes.map((key) => ({
  label: $t(`brand-seo.rules.${key}.entry`), value: key,
})));
const rules = computed(() => pageTypes.filter((key) => !filter.value || filter.value === key).map((key) => {
  const indexing = key === 'scan' && !settings.value?.batch_noindex
    || key === 'support' && settings.value?.support_indexable;
  return {
    key,
    entry: $t(`brand-seo.rules.${key}.entry`),
    access: $t(key === 'support' && settings.value?.support_enabled
      ? 'brand-seo.supportAccess' : `brand-seo.rules.${key}.access`),
    indexing: $t(indexing ? 'brand-seo.indexAllowed' : `brand-seo.rules.${key}.indexing`),
  };
}));
const columns = computed<TableColumnsType<(typeof rules.value)[number]>>(() => [
  { title: $t('brand-seo.entry'), dataIndex: 'entry' },
  { title: $t('brand-seo.access'), dataIndex: 'access' },
  { title: $t('brand-seo.indexing'), dataIndex: 'indexing' },
]);
const statusOptions = computed(() => verificationStatuses.map((value) => ({
  label: $t(`brand-seo.status.${value}`), value,
})));
const verifiedHostOptions = computed(() => settings.value?.verified_hosts.map((host) => ({
  label: host, value: host,
})) ?? []);
const showGuide = ref(false);
const editing = shallowRef<BrandSeo>();
const saving = ref(false);
const saveError = ref('');
const form = reactive<{
  verification_host?: string;
  verification_note: string;
  verification_status: BrandSeo['verification_status'];
}>({
  verification_host: undefined, verification_note: '', verification_status: 'not_started',
});

defineExpose({ reload, saving });

function openEditor() {
  const current = settings.value;
  if (!current) return;
  form.verification_host = current.verification_host ?? undefined;
  form.verification_note = current.verification_note ?? '';
  form.verification_status = current.verification_status;
  saveError.value = '';
  editing.value = current;
}

async function save() {
  const current = editing.value;
  if (!current || saving.value) return;
  saving.value = true;
  saveError.value = '';
  try {
    const updated = await brandSeoApi.update(current, {
      verification_host: form.verification_host || null,
      verification_note: form.verification_note.trim() || null,
      verification_status: form.verification_status,
    });
    if (settings.value?.brand_id === updated.brand_id) settings.value = updated;
    editing.value = undefined;
  } catch (reason) {
    saveError.value = getApiMessage(reason, $t('sites.saveFailed'));
    reload();
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div>
    <header class="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div>
        <p class="mt-1 text-sm text-muted-foreground">{{ $t('brand-seo.summary') }}</p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <Button :loading="loading" @click="reload"><template #icon><RotateCw class="size-4" /></template>{{ $t('brand-seo.refresh') }}</Button>
        <Button type="primary" :disabled="!settings" @click="showGuide = true">
          <template #icon><BookOpenText class="size-4" /></template>
          {{ $t('brand-seo.guide') }}
        </Button>
      </div>
    </header>

    <section class="overflow-hidden rounded-lg border border-border bg-card">
      <div class="flex flex-wrap items-center gap-3 border-b border-border px-4 py-4">
        <Select
          v-model:value="filter"
          :options="pageTypeOptions"
          :placeholder="$t('brand-seo.pageType')"
          :aria-label="$t('brand-seo.pageType')"
          class="w-44"
          allow-clear
        />
      </div>
      <div v-if="error" class="p-4">
        <Alert :message="error" type="error" show-icon>
          <template #action><Button size="small" @click="reload">{{ $t('sites.refresh') }}</Button></template>
        </Alert>
      </div>
      <div v-else-if="loading && !settings" class="p-4">
        <Skeleton active :paragraph="{ rows: 4 }" />
      </div>
      <Table v-else-if="settings" :columns="columns" :data-source="rules" :pagination="false" :scroll="{ x: 640 }" row-key="key" />
      <div v-else class="p-4">
        <Alert :message="$t('brand-seo.selectBrand')" type="info" show-icon />
      </div>
    </section>

    <section v-if="settings" class="mt-5 rounded-lg border border-border bg-card px-4 py-4">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-base font-semibold">{{ $t('brand-seo.verification') }}</h2>
        <Button v-if="administrator && settings.brand_status === 'active'" @click="openEditor">
          <template #icon><SquarePen class="size-4" /></template>
          {{ $t('brand-seo.edit') }}
        </Button>
      </div>
      <Descriptions :column="{ xs: 1, md: 2 }" size="small">
        <DescriptionsItem :label="$t('brand-seo.verifiedHosts')">
          {{ settings.verified_hosts.join('、') || $t('brand-seo.unbound') }}
        </DescriptionsItem>
        <DescriptionsItem :label="$t('brand-seo.recordedStatus')">
          <Tag :color="settings.verification_status === 'verified' ? 'success' : undefined">
            {{ $t(`brand-seo.status.${settings.verification_status}`) }}
          </Tag>
        </DescriptionsItem>
        <DescriptionsItem :label="$t('brand-seo.property')">
          {{ settings.verification_host || '—' }}
        </DescriptionsItem>
        <DescriptionsItem :label="$t('brand-seo.updatedAt')">
          {{ settings.updated_at ? displayTime(settings.updated_at) : '—' }}
        </DescriptionsItem>
        <DescriptionsItem :label="$t('brand-seo.note')" :span="2">
          <span class="whitespace-pre-wrap break-all">{{ settings.verification_note || '—' }}</span>
        </DescriptionsItem>
      </Descriptions>
    </section>

    <Modal
      :open="showGuide && !!settings"
      :title="$t('brand-seo.guide')"
      :footer="null"
      centered
      @cancel="showGuide = false"
    >
      <ol class="list-decimal space-y-2 pl-5">
        <li>{{ $t('brand-seo.steps.property') }}</li>
        <li>{{ $t('brand-seo.steps.record') }}</li>
        <li>{{ $t('brand-seo.steps.inspect') }}</li>
      </ol>
      <a :href="settings?.search_console_guide_url" class="mt-4 inline-block text-primary hover:underline" target="_blank" rel="noopener noreferrer">
        {{ $t('brand-seo.googleGuide') }}
      </a>
    </Modal>

    <Modal
      :open="!!editing"
      :title="$t('brand-seo.edit')"
      :ok-text="$t('sites.save')"
      :cancel-text="$t('sites.cancel')"
      :confirm-loading="saving"
      :mask-closable="false"
      :closable="!saving"
      centered
      @ok="save"
      @cancel="!saving && (editing = undefined)"
    >
      <Alert v-if="saveError" :message="saveError" class="mb-4" type="error" show-icon />
      <Form layout="vertical" :disabled="saving" @finish="save">
        <FormItem for="seo-verification-status" :label="$t('brand-seo.recordedStatus')" required>
          <Select id="seo-verification-status" v-model:value="form.verification_status" :options="statusOptions" />
        </FormItem>
        <FormItem for="seo-verification-host" :label="$t('brand-seo.property')" :required="form.verification_status === 'verified'">
          <Select id="seo-verification-host" v-model:value="form.verification_host" :options="verifiedHostOptions" allow-clear />
        </FormItem>
        <FormItem for="seo-verification-note" :label="$t('brand-seo.note')" :required="form.verification_status === 'verified'">
          <Textarea
            id="seo-verification-note"
            v-model:value="form.verification_note"
            :placeholder="$t('brand-seo.notePlaceholder')"
            :maxlength="500"
            :rows="4"
            show-count
          />
        </FormItem>
      </Form>
    </Modal>
  </div>
</template>
