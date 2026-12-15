<script setup lang="ts">
import type { ManagementDecision } from '#/api/core/management-requests';

import { computed, ref } from 'vue';
import { Undo2, Check, X } from '@vben/icons';
import { useRoute } from 'vue-router';

import {
  Alert,
  Button,
  Descriptions,
  DescriptionsItem,
  Input,
  Modal,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';

import { managementRequestsApi } from '#/api/core/management-requests';
import { getApiMessage, getHttpStatus } from '#/api/request';
import StaffPage from '#/components/staff-page.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';

import {
  displayTime,
  paramText,
  useCatalogLoad,
} from '../catalog/catalog-state';

const route = useRoute();
const auth = useAuthStore();
const { administrator } = useStaffPermissions();
const requestId = computed(
  () => paramText(route.params.requestId) || undefined,
);
const { data, error, loading, reload } = useCatalogLoad(
  requestId,
  managementRequestsApi.read,
);
const canProcess = computed(
  () =>
    administrator.value &&
    data.value &&
    data.value.applicant_id !== auth.session?.user.id,
);
const action = ref<ManagementDecision>();
const note = ref('');
const saving = ref(false);
const actionError = ref('');
const { TextArea } = Input;
const diffColumns = computed(() => [
  { dataIndex: 'label', title: $t('management-requests.field') },
  { dataIndex: 'previous', title: $t('management-requests.current') },
  { dataIndex: 'proposed', title: $t('management-requests.proposed') },
  ...(data.value?.latest_values ? [{ dataIndex: 'latest', title: $t('management-requests.latest') }] : []),
]);
const diffRows = computed(() => {
  if (!data.value) return [];
  const { current_values: current, proposed_values: proposed } = data.value;
  const keys = new Set([...Object.keys(current), ...Object.keys(proposed)]);
  return [...keys].map((key) => ({
    key,
    label: $t('management-requests.fields.' + key),
    latest: data.value?.latest_values?.[key] ?? '—',
    previous: current[key] ?? '—',
    proposed:
      (Object.hasOwn(proposed, key) ? proposed[key] : current[key]) ?? '—',
  }));
});
const actionTitle = computed(() =>
  action.value ? $t('management-requests.actionsByType.' + action.value) : '',
);

function start(decision: ManagementDecision) {
  action.value = decision;
  note.value = '';
  actionError.value = '';
}

async function confirm() {
  if (!data.value || !action.value || saving.value) return;
  const submittedNote = note.value.trim();
  if (['reject','apply'].includes(action.value) && !submittedNote) {
    actionError.value = $t('management-requests.noteRequired');
    return;
  }
  saving.value = true;
  actionError.value = '';
  try {
    const updated = await managementRequestsApi.process(
      data.value,
      action.value,
      submittedNote,
    );
    data.value = updated;
    action.value = undefined;
  } catch (fault) {
    actionError.value = getApiMessage(
      fault,
      $t('management-requests.processFailed'),
    );
    if ([409, 412].includes(getHttpStatus(fault) ?? 0)) reload();
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <StaffPage>
    <RouterLink
      class="mb-3 inline-block text-sm text-primary hover:underline"
      :to="{ name: 'BatchReviews', query: { section: route.query.section === 'mine' ? 'mine' : 'management' } }"
    >
      {{ $t('management-requests.back') }}
    </RouterLink>
    <header class="mb-5 flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-2xl font-semibold">
        {{ $t('management-requests.detail') }}
      </h1>
      <Button v-if="data?.state === 'pending' && data.applicant_id === auth.session?.user.id" @click="start('withdraw')">
        <template #icon><Undo2 class="size-4" /></template>{{ $t('management-requests.actionsByType.withdraw') }}
      </Button>
      <div v-if="canProcess && data" class="flex gap-2">
        <template v-if="data.state === 'pending'">
          <Button @click="start('reject')"><template #icon><X class="size-4" /></template>{{
            $t('management-requests.actionsByType.reject')
          }}</Button>
          <Button type="primary" @click="start('approve')"><template #icon><Check class="size-4" /></template>{{
            $t('management-requests.actionsByType.approve')
          }}</Button>
        </template>
        <Button
          v-if="data.state === 'approved'"
          type="primary"
          @click="start('apply')"
          >{{ $t('management-requests.actionsByType.apply') }}</Button
        >
      </div>
    </header>
    <Alert v-if="error" class="mb-4" type="error" show-icon :message="error">
      <template #action
        ><Button size="small" @click="reload">{{
          $t('management-requests.refresh')
        }}</Button></template
      >
    </Alert>
    <Skeleton v-else-if="loading && !data" active />
    <template v-else-if="data">
      <section class="mb-5 rounded-lg border border-border bg-card p-4">
        <Descriptions
          :column="{ xs: 1, md: 2 }"
          :title="data.target_label"
          size="small"
        >
          <DescriptionsItem :label="$t('management-requests.type')">{{
            $t('management-requests.types.' + data.request_type)
          }}</DescriptionsItem>
          <DescriptionsItem :label="$t('management-requests.status')"
            ><Tag>{{
              $t('management-requests.states.' + data.state)
            }}</Tag></DescriptionsItem
          >
          <DescriptionsItem v-if="data.withdrawn_at" :label="$t('management-requests.withdrawnAt')">{{ displayTime(data.withdrawn_at) }}</DescriptionsItem>
          <DescriptionsItem :label="$t('management-requests.brand')">{{
            data.brand_name || '—'
          }}</DescriptionsItem>
          <DescriptionsItem :label="$t('management-requests.applicant')">{{
            data.applicant_name
          }}</DescriptionsItem>
          <DescriptionsItem :label="$t('management-requests.submittedAt')">{{
            displayTime(data.submitted_at)
          }}</DescriptionsItem>
          <DescriptionsItem
            v-if="data.target_version"
            :label="$t('management-requests.targetVersion')"
            >{{ data.target_version }}</DescriptionsItem
          >
          <DescriptionsItem :label="$t('management-requests.reason')" :span="2"
            ><span class="whitespace-pre-wrap break-all">{{
              data.reason
            }}</span></DescriptionsItem
          >
        </Descriptions>
      </section>
      <section
        class="mb-5 overflow-hidden rounded-lg border border-border bg-card"
      >
        <h2 class="border-b border-border p-4 text-base font-semibold">
          {{ $t('management-requests.comparison') }}
        </h2>
        <Table
          :data-source="diffRows"
          :columns="diffColumns"
          :pagination="false"
          row-key="key"
          :scroll="{ x: 580 }"
        >
          <template #bodyCell="{ text }"
            ><span class="whitespace-pre-wrap break-all">{{
              text
            }}</span></template
          >
        </Table>
      </section>
      <section
        v-if="data.reviewed_at"
        class="rounded-lg border border-border bg-card p-4"
      >
        <Descriptions
          :column="{ xs: 1, md: 2 }"
          :title="$t('management-requests.result')"
          size="small"
        >
          <DescriptionsItem :label="$t('management-requests.reviewer')">{{
            data.reviewer_name
          }}</DescriptionsItem>
          <DescriptionsItem :label="$t('management-requests.reviewedAt')">{{
            displayTime(data.reviewed_at)
          }}</DescriptionsItem>
          <DescriptionsItem
            v-if="data.decision_note"
            :label="$t('management-requests.reviewNote')"
            :span="2"
            ><span class="whitespace-pre-wrap break-all">{{
              data.decision_note
            }}</span></DescriptionsItem
          >
          <DescriptionsItem
            v-if="data.implemented_at"
            :label="$t('management-requests.implementedBy')"
            >{{ data.implementer_name }}</DescriptionsItem
          >
          <DescriptionsItem
            v-if="data.implemented_at"
            :label="$t('management-requests.implementedAt')"
            >{{ displayTime(data.implemented_at) }}</DescriptionsItem
          >
          <DescriptionsItem
            v-if="data.implementation_note"
            :label="$t('management-requests.implementationNote')"
            :span="2"
            ><span class="whitespace-pre-wrap break-all">{{
              data.implementation_note
            }}</span></DescriptionsItem
          >
          <DescriptionsItem
            v-if="data.result_brand_id && data.request_type !== 'brand_delete'"
            :label="$t('management-requests.brand')"
          >
            <RouterLink
              :to="{
                name: 'BrandPublicProfile',
                params: { brandId: data.result_brand_id },
              }"
              >{{ $t('management-requests.openBrand') }}</RouterLink
            >
          </DescriptionsItem>
        </Descriptions>
      </section>
    </template>
    <Modal
      :open="Boolean(action)"
      centered
      :title="actionTitle"
      :ok-text="actionTitle"
      :cancel-text="$t('catalog.cancel')"
      :confirm-loading="saving"
      :mask-closable="!saving"
      @ok="confirm"
      @cancel="!saving && (action = undefined)"
    >
      <Alert
        v-if="actionError"
        class="mb-4"
        type="error"
        show-icon
        :message="actionError"
      />
      <p v-if="action === 'withdraw'">{{ data?.target_label }}</p>
      <p v-if="action === 'approve'">{{ $t(data?.target_kind || data?.request_type.startsWith('brand_') ? 'management-requests.auto' : 'management-requests.manual') }}</p>
      <label v-if="action !== 'withdraw'" class="mb-2 block" for="management-decision-note">{{
        $t(
          action === 'apply'
            ? 'management-requests.implementationNote'
            : 'management-requests.reviewNote',
        )
      }}</label>
      <TextArea
        v-if="action !== 'withdraw'"
        id="management-decision-note"
        v-model:value="note"
        :rows="4"
        :maxlength="2000"
        :disabled="saving"
        :placeholder="$t('management-requests.textHint')"
      />
    </Modal>
  </StaffPage>
</template>
