<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';
import type { Dayjs } from 'dayjs';

import type { LoginEvent } from '#/api/core/audit';

import { computed, ref, shallowRef } from 'vue';

import { $te, i18n } from '@vben/locales';

import {
  Alert,
  DatePicker,
  Empty,
  Input,
  Select,
  Skeleton,
  Table,
  Tag,
} from 'ant-design-vue';
import dayjs from 'dayjs';

import { queryLoginEvents } from '#/api/core/audit';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import { useCatalogLoad, useTableSearch } from '../catalog/catalog-state';

const props = defineProps<{ compact: boolean }>();
const account = ref('');
const ip = ref('');
const method = ref<LoginEvent['method']>();
const outcome = ref<LoginEvent['outcome']>();
const date = shallowRef<Dayjs>();
const filters = computed(() => ({
  account_contains: account.value.trim() || undefined,
  ip_contains: ip.value.trim() || undefined,
  method: method.value,
  outcome: outcome.value,
  from: date.value?.startOf('day').toISOString(),
  to: date.value?.add(1, 'day').startOf('day').toISOString(),
}));
const applied = shallowRef(filters.value);
const page = ref(1);
const size = ref(20);
const { data, error, loading, reload } = useCatalogLoad(
  computed(() => ({
    ...applied.value,
    page: page.value,
    page_size: size.value,
  })),
  queryLoginEvents,
);
const { apply, schedule } = useTableSearch(() => paginate(1, size.value));

function paginate(next: number, perPage: number) {
  schedule.cancel();
  page.value =
    applied.value === filters.value && perPage === size.value ? next : 1;
  applied.value = filters.value;
  size.value = perPage;
}

function reset() {
  account.value = '';
  ip.value = '';
  method.value = undefined;
  outcome.value = undefined;
  date.value = undefined;
  apply();
}

function disabledDate(value: Dayjs) {
  const now = dayjs();
  return (
    value.isAfter(now, 'day') || value.isBefore(now.subtract(90, 'day'), 'day')
  );
}

const methods = computed(() =>
  ['password', 'email_code'].map((value) => ({
    label: $t(`audit.login.methods.${value}`),
    value,
  })),
);
const outcomes = computed(() =>
  ['success', 'failure'].map((value) => ({
    label: $t(`audit.outcomes.${value}`),
    value,
  })),
);
const regions = computed(
  () => new Intl.DisplayNames(i18n.global.locale.value, { type: 'region' }),
);

function name(group: 'browsers' | 'devices', key: string) {
  const path = `audit.login.${group}.${key}`;
  return $te(path) ? $t(path) : $t('analytics.unknown');
}

const rows = computed(() =>
  data.value?.items.map((entry) => ({
    ...entry,
    time: dayjs(entry.occurred_at).format('YYYY-MM-DD HH:mm:ss'),
    ip: entry.ip || $t('analytics.unknown'),
    region: /^[A-Z]{2}$/.test(entry.region)
      ? regions.value.of(entry.region)
      : $t('analytics.unknown'),
    browser: name('browsers', entry.browser),
    device: name('devices', entry.device),
    method: $t(`audit.login.methods.${entry.method}`),
  })),
);
const columns = computed<TableColumnsType>(() => [
  {
    title: $t('audit.login.time'),
    key: 'time',
    dataIndex: 'time',
    width: props.compact ? undefined : 180,
  },
  ...(props.compact
    ? []
    : [
        {
          title: $t('audit.login.account'),
          key: 'account',
          dataIndex: 'account',
          width: 178,
        },
        { title: $t('audit.login.ip'), key: 'ip', dataIndex: 'ip', width: 164 },
        { title: $t('audit.login.region'), dataIndex: 'region', width: 148 },
        {
          title: $t('analytics.dimensions.browser'),
          dataIndex: 'browser',
          width: 110,
        },
        {
          title: $t('analytics.dimensions.device'),
          dataIndex: 'device',
          width: 106,
        },
        { title: $t('audit.login.method'), dataIndex: 'method', width: 122 },
      ]),
  { title: $t('audit.login.outcome'), key: 'outcome', width: 116 },
]);

defineExpose({ apply, loading, reload, reset });
</script>

<template>
  <div class="overflow-hidden rounded-lg border border-border bg-card">
    <form
      autocomplete="off"
      class="grid grid-cols-2 gap-2 p-3 sm:flex sm:flex-wrap"
      @submit.prevent="apply"
    >
      <Input
        v-model:value="account"
        :aria-label="$t('audit.login.account')"
        :placeholder="$t('audit.login.account')"
        :maxlength="254"
        class="col-span-2 sm:!w-52"
        allow-clear
        @press-enter.prevent="apply"
        @change="schedule"
      />
      <Input
        v-model:value="ip"
        :aria-label="$t('audit.login.ip')"
        :placeholder="$t('audit.login.ip')"
        :maxlength="45"
        class="col-span-2 sm:!w-44"
        allow-clear
        @press-enter.prevent="apply"
        @change="schedule"
      />
      <Select
        v-model:value="method"
        :aria-label="$t('audit.login.method')"
        :options="methods"
        :placeholder="$t('audit.login.method')"
        class="sm:w-40"
        allow-clear
        @change="apply"
      />
      <Select
        v-model:value="outcome"
        :aria-label="$t('audit.login.outcome')"
        :options="outcomes"
        :placeholder="$t('audit.login.outcome')"
        class="sm:w-32"
        allow-clear
        @change="apply"
      />
      <DatePicker
        v-model:value="date"
        :aria-label="$t('audit.login.time')"
        :placeholder="$t('audit.login.time')"
        :disabled-date="disabledDate"
        class="col-span-2 sm:w-40"
        @change="apply"
      />
    </form>
    <Alert v-if="error" class="m-3" :message="error" show-icon type="error" />
    <Skeleton v-else-if="loading && !data" class="p-4" active />
    <template v-else-if="data">
      <Table
        :columns="columns"
        :data-source="rows"
        :loading="{ spinning: loading, delay: 200 }"
        :pagination="false"
        :scroll="compact ? undefined : { x: 1124 }"
        :size="compact ? 'small' : 'middle'"
        row-key="id"
        table-layout="fixed"
      >
        <template #emptyText>
          <Empty
            :description="$t('audit.empty')"
            :image="Empty.PRESENTED_IMAGE_SIMPLE"
          />
        </template>
        <template #bodyCell="{ column, record, text }">
          <template v-if="column.key === 'outcome'">
            <Tag :color="record.outcome === 'success' ? 'green' : 'orange'">
              {{ $t(`audit.outcomes.${record.outcome}`) }}
            </Tag>
            <div v-if="compact" class="mt-1 text-xs text-muted-foreground">
              {{ record.method }}
            </div>
          </template>
          <div v-else-if="compact" class="space-y-1">
            <div class="font-medium">{{ record.time }}</div>
            <div class="break-all">{{ record.account }}</div>
            <div class="break-all font-mono text-xs">{{ record.ip }}</div>
            <div class="text-xs text-muted-foreground">
              {{ record.region }} · {{ record.browser }} · {{ record.device }}
            </div>
          </div>
          <span v-else-if="column.key === 'ip'" class="break-all font-mono">{{
            text
          }}</span>
          <span v-else-if="column.key === 'account'" class="break-all">{{
            text
          }}</span>
          <template v-else>{{ text }}</template>
        </template>
      </Table>
      <CatalogPagination
        :current="page"
        :page-size="size"
        :total="data.total"
        @change="paginate"
      />
    </template>
  </div>
  <div class="mt-2 text-right text-xs text-muted-foreground">
    <a
      href="https://db-ip.com"
      rel="noreferrer"
      target="_blank"
      class="hover:underline"
    >
      IP Geolocation by DB-IP
    </a>
  </div>
</template>
