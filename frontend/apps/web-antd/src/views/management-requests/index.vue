<script setup lang="ts">
import type {
  ManagementRequest,
  ManagementRequestFilters,
  ManagementRequestState,
  ManagementRequestType,
} from '#/api/core/management-requests';

import { computed, ref, watch } from 'vue';
import { useRouter } from 'vue-router';

import { Alert, Button, Select, Table, Tag } from 'ant-design-vue';

import { getBrandOptionsApi } from '#/api/core/brands';
import {
  managementRequestStates,
  managementRequestTypes,
  managementRequestsApi,
} from '#/api/core/management-requests';
import { Plus } from '@vben/icons';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import { displayTime, useCatalogLoad } from '../catalog/catalog-state';
import CreateDialog from './create-dialog.vue';

const props = defineProps<{ mine: boolean }>();
const router = useRouter();
const selectedBrand = ref<string>();
const selectedType = ref<ManagementRequestType>();
const selectedState = ref<ManagementRequestState>();
const page = ref(1);
const pageSize = ref(20);
const creating = ref(false);
const filters = computed<ManagementRequestFilters>(() => ({
  mine: props.mine,
  brand_id: selectedBrand.value,
  page: page.value,
  page_size: pageSize.value,
  request_type: selectedType.value,
  state: selectedState.value,
}));
const { data, error, loading, reload } = useCatalogLoad(
  filters,
  managementRequestsApi.list,
);
const brands = useCatalogLoad(ref(1), async (_key, signal) => {
  const options: { label: string; value: string }[] = [];
  for (let cursor = 1; ; cursor += 1) {
    const result = await getBrandOptionsApi(cursor, signal);
    options.push(
      ...result.items.map((item) => ({
        label: item.internal_name,
        value: item.id,
      })),
    );
    if (result.items.length === 0 || options.length >= result.total)
      return options;
  }
});
const brandOptions = computed(() => brands.data.value ?? []);
const requestTypes = computed(() =>
  managementRequestTypes.filter((type) =>
    ['security_change', 'member_change', 'formal_delete'].includes(type) && data.value?.enabled_types.includes(type),
  ),
);
const typeOptions = computed(() =>
  managementRequestTypes.map((value) => ({
    label: $t('management-requests.types.' + value),
    value,
  })),
);
const stateOptions = computed(() =>
  managementRequestStates.map((value) => ({
    label: $t('management-requests.states.' + value),
    value,
  })),
);
const stateColors: Record<ManagementRequestState, string> = {
  withdrawn: 'default',
  applied: 'green',
  approved: 'blue',
  conflict: 'orange',
  pending: 'gold',
  rejected: 'red',
};
const columns = computed(() => [
  {
    key: 'target_label',
    title: $t('management-requests.target'),
    dataIndex: 'target_label',
  },
  {
    key: 'request_type',
    title: $t('management-requests.type'),
    dataIndex: 'request_type',
  },
  {
    key: 'brand_name',
    title: $t('management-requests.brand'),
    dataIndex: 'brand_name',
  },
  {
    key: 'applicant_name',
    title: $t('management-requests.applicant'),
    dataIndex: 'applicant_name',
  },
  { key: 'state', title: $t('management-requests.status'), dataIndex: 'state' },
  {
    key: 'submitted_at',
    title: $t('management-requests.submittedAt'),
    dataIndex: 'submitted_at',
  },
  { key: 'actions', title: $t('management-requests.actions'), width: 100 },
]);
watch([selectedBrand, selectedType, selectedState], () => (page.value = 1), {
  flush: 'sync',
});

function detail(id: string) {
  return { name: 'ManagementRequestDetail', params: { requestId: id }, query: { section: props.mine ? 'mine' : 'management' } };
}

function created(id: string) {
  creating.value = false;
  reload();
  void router.push(detail(id));
}
</script>

<template>
  <div>
    <section class="overflow-hidden rounded-lg border border-border bg-card">
      <div class="flex flex-wrap items-center gap-3 border-b border-border p-4">
        <slot name="source" />
        <Select
          v-model:value="selectedBrand"
          class="w-44"
          :options="brandOptions"
          :placeholder="$t('management-requests.brand')"
          :aria-label="$t('management-requests.brand')"
          allow-clear
        />
        <Select
          v-model:value="selectedType"
          class="w-44"
          :options="typeOptions"
          :placeholder="$t('management-requests.type')"
          :aria-label="$t('management-requests.type')"
          allow-clear
        />
        <Select
          v-model:value="selectedState"
          class="w-44"
          :options="stateOptions"
          :placeholder="$t('management-requests.status')"
          :aria-label="$t('management-requests.status')"
          allow-clear
        />
        <Button v-if="requestTypes.length" type="primary" @click="creating = true">
          <template #icon><Plus class="size-4" /></template>{{ $t('management-requests.newRequest') }}
        </Button>
        <Button @click="reload">{{ $t('management-requests.refresh') }}</Button>
      </div>
      <Alert
        v-if="error || brands.error.value"
        class="m-4"
        type="error"
        show-icon
        :message="error || brands.error.value"
      />
      <Alert
        v-else-if="data && data.enabled_types.length === 0"
        class="m-4"
        type="info"
        show-icon
        :message="$t('management-requests.submissionsDisabled')"
      />
      <Table
        row-key="id"
        :columns="columns"
        :data-source="data?.items ?? []"
        :loading="loading"
        :pagination="false"
        :scroll="{ x: 900 }"
      >
        <template #bodyCell="{ column, record: rawRecord, text }">
          <template v-if="column.key === 'actions'"
            ><RouterLink :to="detail(rawRecord.id)">{{
              $t('management-requests.open')
            }}</RouterLink></template
          >
          <template v-else-if="column.key === 'request_type'">{{
            $t(
              'management-requests.types.' +
                (rawRecord as ManagementRequest).request_type,
            )
          }}</template>
          <Tag
            v-else-if="column.key === 'state'"
            :color="stateColors[(rawRecord as ManagementRequest).state]"
            >{{
              $t(
                'management-requests.states.' +
                  (rawRecord as ManagementRequest).state,
              )
            }}</Tag
          >
          <template v-else-if="column.key === 'submitted_at'">{{
            displayTime(rawRecord.submitted_at)
          }}</template>
          <template v-else>{{ text || '—' }}</template>
        </template>
      </Table>
      <CatalogPagination
        :current="page"
        :page-size="pageSize"
        :total="data?.total ?? 0"
        @change="
          (next, size) => {
            page = next;
            pageSize = size;
          }
        "
      />
    </section>
    <CreateDialog
      v-if="creating"
      :brand-options="brandOptions"
      :request-types="requestTypes"
      @close="creating = false"
      @created="created"
    />
  </div>
</template>
