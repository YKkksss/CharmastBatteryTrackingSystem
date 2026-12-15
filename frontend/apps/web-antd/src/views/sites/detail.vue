<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';
import type { SiteBinding, SiteCheckResult } from '#/api/core/sites';

import { computed, onMounted, ref, useTemplateRef, watch } from 'vue';
import { CircleCheckBig, Plus, RotateCw, SquarePen, Link2, Unlink2 } from '@vben/icons';

import {
  Alert, Button, message, Select, Descriptions, DescriptionsItem, Modal, Skeleton, Tag,
} from 'ant-design-vue';

import { sitesApi } from '#/api/core/sites';
import { getApiMessage } from '#/api/request';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { displayTime, useCatalogLoad } from '../catalog/catalog-state';
import { usePendingRequests } from '../management-requests/use-pending';
import BrandSeo from './brand-seo.vue';
import FormDialog from './form-dialog.vue';
import { bindingColors, platformLabel, reasonText, tlsStatus } from './site-display';

const props = defineProps<{
  brand: BrandWorkspace;
  initialDomain?: string;
  initialSeo?: boolean;
  visible: boolean;
  website?: null | string;
}>();
const emit = defineEmits<{ changed: []; showProfile: [] }>();
const { administrator } = useStaffPermissions();
const selected = ref(props.initialDomain);
const seoOpen = ref(props.initialSeo);
const seo = useTemplateRef<InstanceType<typeof BrandSeo>>('seo');
const seoPanel = useTemplateRef('seoPanel');
const dialog = useTemplateRef<InstanceType<typeof FormDialog>>('dialog');
const form = ref<'add' | 'edit' | 'switch'>();
const domains = useCatalogLoad(computed(() => props.brand.id), async (brand_id, signal) => {
  const rows: SiteBinding[] = [];
  for (let page = 1; ; page++) {
    const result = await sitesApi.list({ brand_id, page, page_size: 100 }, signal);
    rows.push(...result.items);
    if (!result.items.length || rows.length >= result.total) break;
  }
  return rows.filter((row) => row.id && row.brand_id === brand_id);
});
const options = computed(() => domains.data.value?.map((row) => ({
  label: row.host, value: row.id!,
})) ?? []);
watch(domains.data, (rows) => {
  if (!rows || rows.some((row) => row.id === selected.value)) return;
  selected.value = rows.find((row) => row.active_for_new_routes)?.id ?? rows[0]?.id ?? undefined;
});
const id = computed(() => domains.data.value?.find((row) => row.id === selected.value)?.id ?? undefined);
const { data: site, error, loading, reload } = useCatalogLoad(id, sitesApi.read);
const saving = ref(false);
const isBusy = computed<boolean>(() => saving.value || !!dialog.value?.submitting || !!seo.value?.saving);
const website = computed(() => props.website || site.value?.official_site_url || '');
const { targets, refresh: refreshPending, removing } = usePendingRequests();
const canAdd = computed(() => !removing.value.has(props.brand.id) && props.brand.status === 'active');
const actionError = ref('');
const checking = computed(() => site.value?.binding_status === 'checking');
const canEdit = computed(() => canAdd.value && site.value?.brand_status === 'active' && site.value.state !== 'retired');

function changed() {
  domains.reload();
  seo.value?.reload();
  emit('changed');
}

function saved(record: SiteBinding) {
  form.value = undefined;
  actionError.value = '';
  if (id.value === record.id) {
    reload();
    return;
  }
  selected.value = record.id ?? undefined;
  changed();
}

function refresh() {
  domains.reload();
  reload();
}

watch(id, () => { actionError.value = ''; });
watch(site, (current, previous) => {
  if (current && previous && current.id === previous.id &&
    (previous.binding_status !== current.binding_status || previous.version !== current.version)) {
    changed();
  }
});
onMounted(() => {
  if (props.initialSeo) seoPanel.value?.scrollIntoView({ block: 'start' });
});
defineExpose({ isBusy });
const result = computed(() => site.value?.verification_result);
const code = computed(() => result.value?.error ?? site.value?.verification_job_error);
const steps = computed<{ label: string; status: string }[]>(() => [
  { label: 'dns', status: result.value?.dns ?? (site.value?.state === 'verified' ? 'passed' : 'not_checked') },
  { label: 'https', status: site.value ? tlsStatus(site.value) : 'not_checked' },
  { label: 'identity', status: result.value?.identity ?? 'not_checked' },
]);

watch([checking, loading, () => props.visible], ([pending, fetching, visible], _previous, onCleanup) => {
  if (visible && pending && !fetching) {
    const timer = setTimeout(reload, 2000);
    onCleanup(() => clearTimeout(timer));
  }
});

async function verify() {
  if (!site.value || saving.value) return;
  saving.value = true;
  actionError.value = '';
  try {
    await sitesApi.verify(site.value, crypto.randomUUID());
    reload();
  } catch (reason) {
    actionError.value = getApiMessage(reason, $t('sites.saveFailed'));
    reload();
  } finally {
    saving.value = false;
  }
}

function toggle() {
  const binding = site.value;
  if (!binding || saving.value) return;
  if (!administrator.value) {
    form.value = 'switch';
    return;
  }
  const enable = !binding.active_for_new_routes;
  Modal.confirm({
    title: $t(enable ? 'sites.enable' : 'sites.pause'),
    content: $t(enable ? 'sites.confirmEnable' : 'sites.confirmPause'),
    okText: $t('sites.confirm'),
    cancelText: $t('sites.cancel'),
    async onOk() {
      saving.value = true;
      actionError.value = '';
      try {
        await sitesApi.update(binding, { active_for_new_routes: enable });
      } catch (reason) {
        actionError.value = getApiMessage(reason, $t('sites.saveFailed'));
      } finally {
        saving.value = false;
        reload();
      }
    },
  });
}

function stepColor(status: string) {
  return status === 'passed' ? 'success' : ['expired', 'failed'].includes(status) ? 'error' : undefined;
}

function checkTime(result?: null | SiteCheckResult, fallback?: null | string) {
  const time = result?.checked_at ?? fallback;
  return time ? displayTime(time) : '—';
}
</script>

<template>
  <div class="space-y-5">
    <header class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex min-w-0 flex-1 flex-wrap items-center gap-3">
        <span class="font-medium">{{ $t('sites.host') }}</span>
        <Select
          v-if="options.length"
          :value="id"
          :aria-label="$t('sites.host')"
          :options="options"
          :disabled="isBusy"
          class="w-80 max-w-full"
          show-search
          option-filter-prop="label"
          @change="(value) => selected = String(value)"
        />
        <Tag v-else-if="domains.data.value">{{ $t('sites.states.unbound') }}</Tag>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <Button :loading="loading || domains.loading.value" @click="refresh">
          <template #icon><RotateCw class="size-4" /></template>{{ $t('sites.refresh') }}
        </Button>
        <Button v-if="canAdd" type="primary" :disabled="!website || isBusy || loading || domains.loading.value" @click="form = 'add'">
          <template #icon><Plus class="size-4" /></template>{{ $t('sites.add') }}
        </Button>
      </div>
    </header>
    <Alert v-if="canAdd && !website && !loading && !domains.loading.value" type="info" :message="$t('sites.websiteMissing')" show-icon>
      <template #action>
        <Button size="small" @click="emit('showProfile')">{{ $t('page.brand.basicInfo') }}</Button>
      </template>
    </Alert>
    <Alert v-if="domains.error.value || error || actionError" :message="domains.error.value || error || actionError" type="error" show-icon />
    <Skeleton v-if="(domains.loading.value || loading) && !site" active />
    <div v-if="site" class="space-y-4">
      <section>
        <div class="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-base font-semibold">{{ $t('sites.binding') }}</h3>
          <div v-if="canEdit" class="flex flex-wrap gap-2">
            <Button :disabled="targets.has(site.id) || !website || checking || saving || loading" @click="form = 'edit'"><template #icon><SquarePen class="size-4" /></template>{{ $t(targets.has(site.id) ? 'management-requests.pending' : 'sites.edit') }}</Button>
            <Button
              v-if="site.active_for_new_routes || (site.state === 'verified' && site.tls_current)"
              :disabled="targets.has(site.id) || checking || saving || loading"
              @click="toggle"
            ><template #icon><component :is="site.active_for_new_routes ? Unlink2 : Link2" class="size-4" /></template>{{ $t(site.active_for_new_routes ? 'sites.pause' : 'sites.enable') }}</Button>
          </div>
        </div>
        <Descriptions :column="{ xs: 1, sm: 2, xl: 3 }">
          <DescriptionsItem :label="$t('sites.brand')">{{ site.brand_name }}</DescriptionsItem>
          <DescriptionsItem :label="$t('sites.host')"><span class="break-all">{{ site.host }}</span></DescriptionsItem>
          <DescriptionsItem :label="$t('sites.platform')">{{ platformLabel(site.platform) }}</DescriptionsItem>
          <DescriptionsItem :label="$t('sites.officialSite')">
            <span class="break-all">{{ website || '—' }}</span>
          </DescriptionsItem>
          <DescriptionsItem :label="$t('sites.state')">
            <Tag :color="bindingColors[site.binding_status]">{{ $t('sites.states.' + site.binding_status) }}</Tag>
            <Tag v-if="site.active_for_new_routes && site.tls_current" color="blue">{{ $t('sites.active') }}</Tag>
          </DescriptionsItem>
          <DescriptionsItem :label="$t('sites.lastCheck')">{{ checkTime(result, site.last_checked_at) }}</DescriptionsItem>
        </Descriptions>
        <Alert v-if="site.has_existing_routes" :message="$t('sites.retainedRoutes')" type="info" show-icon />
      </section>

      <section class="border-t border-border pt-4">
        <div class="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-base font-semibold">{{ $t('sites.checksTitle') }}</h3>
          <Button v-if="canEdit && administrator" :disabled="checking || loading" :loading="saving" @click="verify">
            <template #icon><CircleCheckBig class="size-4" /></template>{{ $t('sites.verify') }}
          </Button>
        </div>
        <div class="mb-4 grid gap-3 sm:grid-cols-3">
          <div v-for="step in steps" :key="step.label" class="rounded-md border border-border p-3">
            <div class="mb-2 font-medium">{{ $t('sites.' + step.label) }}</div>
            <Tag :color="stepColor(step.status)">{{ $t('sites.checks.' + step.status) }}</Tag>
            <div v-if="step.label === 'https' && site.tls_expires_at" class="mt-2 text-sm text-muted-foreground">
              {{ $t('sites.expiration', { time: displayTime(site.tls_expires_at) }) }}
            </div>
          </div>
        </div>
        <Alert v-if="checking" :message="$t('sites.states.checking')" type="info" show-icon />
        <Alert v-else-if="code" :message="reasonText(code)" type="error" show-icon />
        <div v-if="result?.endpoints?.length" class="mt-4 space-y-2">
          <div v-for="endpoint in result.endpoints" :key="endpoint.address" class="flex flex-wrap gap-x-3 gap-y-1 text-sm">
            <span class="font-medium">{{ endpoint.address }}</span>
            <span>HTTPS · {{ $t('sites.checks.' + endpoint.tls) }}</span>
            <span v-if="endpoint.http_status">HTTP {{ endpoint.http_status }}</span>
            <span v-if="endpoint.error" class="text-destructive">{{ reasonText(endpoint.error) }}</span>
          </div>
        </div>
      </section>

      <section class="border-t border-border pt-4">
        <h3 class="mb-3 text-base font-semibold">{{ $t('sites.history') }}</h3>
        <p v-if="site.history.length === 0" class="text-muted-foreground">{{ $t('sites.emptyHistory') }}</p>
        <ul v-else class="divide-y divide-border">
          <li v-for="entry in site.history" :key="entry.id" class="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
            <span>{{ checkTime(entry.result, entry.finished_at || entry.created_at) }}</span>
            <Tag v-if="entry.result?.error || entry.state === 'failed'" color="error">{{ $t('sites.states.failed') }}</Tag>
            <Tag v-else-if="entry.state === 'succeeded'" color="success">{{ $t('sites.states.verified') }}</Tag>
            <Tag v-else color="processing">{{ $t('sites.states.checking') }}</Tag>
            <span v-if="entry.result?.error || entry.last_error">{{ reasonText(entry.result?.error || entry.last_error) }}</span>
          </li>
        </ul>
      </section>
    </div>
    <details ref="seoPanel" :open="initialSeo" class="border-t border-border pt-4" @toggle="seoOpen = !!seoPanel?.open">
      <summary class="cursor-pointer text-base font-semibold">{{ $t('brand-seo.shortTitle') }}</summary>
      <BrandSeo v-if="seoOpen" ref="seo" class="mt-4" :brand-id="brand.id" />
    </details>
    <FormDialog
      v-if="form && canAdd"
      ref="dialog"
      :brand-id="brand.id"
      :brand-name="brand.internal_name"
      :website="website"
      :legacy="!props.website"
      :open="true"
      :site="form === 'add' ? undefined : site"
      :switching="form === 'switch'"
      @requested="form = undefined; refreshPending(); message.success($t('management-requests.sent')); emit('changed')"
      @close="form = undefined"
      @saved="saved"
    />
  </div>
</template>
