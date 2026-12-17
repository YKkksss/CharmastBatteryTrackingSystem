<script lang="ts" setup>
import { computed, ref, watch } from 'vue';

import {
  Alert,
  Descriptions,
  DescriptionsItem,
  InputNumber,
  Modal,
  Spin,
} from 'ant-design-vue';

import { analyticsApi } from '#/api/core/analytics';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { useCatalogLoad } from '../catalog/catalog-state';
import { collectionStatus, statisticsTime } from './statistics-format';

const emit = defineEmits<{ saved: [] }>();
const open = defineModel<boolean>('open', { required: true });
const query = computed(() => open.value || undefined);
const { data, error, loading } = useCatalogLoad(query, (_open, signal) =>
  analyticsApi.settings(signal),
);
const retention = ref<number>();
const failure = ref('');
const saving = ref(false);
const changed = computed(() => retention.value !== data.value?.retention_days);
watch(data, (value) => {
  retention.value = value?.retention_days;
  failure.value = '';
});

async function save() {
  if (!data.value?.can_edit || !changed.value) {
    open.value = false;
    return;
  }
  if (!retention.value || saving.value) return;
  saving.value = true;
  failure.value = '';
  try {
    await analyticsApi.updateRetention(retention.value);
    emit('saved');
    open.value = false;
  } catch (reason) {
    failure.value = getApiMessage(reason, $t('analytics.saveFailed'));
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Modal
    v-model:open="open"
    :confirm-loading="saving"
    :ok-button-props="{ disabled: loading || (changed && !retention) }"
    :ok-text="
      data?.can_edit && changed ? $t('analytics.save') : $t('analytics.close')
    "
    :title="$t('analytics.policy')"
    centered
    width="650px"
    @ok="save"
  >
    <Alert
      v-if="error || failure"
      :message="error || failure"
      class="mb-4"
      show-icon
      type="error"
    />
    <Spin :spinning="loading">
      <Descriptions :column="1" bordered size="small">
        <DescriptionsItem :label="$t('analytics.enabledAt')">
          {{
            statisticsTime(data?.enabled_at) ||
            (data ? $t(`analytics.${ collectionStatus(data)}`) : '')
          }}
        </DescriptionsItem>
        <DescriptionsItem :label="$t('analytics.timezone')">
Asia/Shanghai
</DescriptionsItem>
        <DescriptionsItem :label="$t('analytics.retention')">
          <InputNumber
            v-if="data?.can_edit"
            v-model:value="retention"
            :aria-label="$t('analytics.retention')"
            :min="1"
            :max="365"
            :precision="0"
            class="mr-2"
          />
          <span v-else-if="data">{{ data.retention_days }} </span>
          {{ $t('analytics.days') }}
        </DescriptionsItem>
        <DescriptionsItem :label="$t('analytics.detailRetention')">
          {{ $t('analytics.detailRetentionHint') }}
        </DescriptionsItem>
      </Descriptions>
      <p v-if="data?.can_edit" class="mt-2 text-muted-foreground">
        {{ $t('analytics.retentionHint') }}
      </p>
      <dl class="mb-2 mt-5 grid gap-2 text-sm">
        <dt class="font-medium">PV</dt>
        <dd>{{ $t('analytics.policyPv') }}</dd>
        <dt class="font-medium">{{ $t('analytics.uv') }}</dt>
        <dd>{{ $t('analytics.policyUv') }}</dd>
        <dt class="font-medium">{{ $t('analytics.dimensions.source') }}</dt>
        <dd>{{ $t('analytics.policySource') }}</dd>
        <dt class="font-medium">{{ $t('analytics.dimensions.region') }}</dt>
        <dd>{{ $t('analytics.policyRegion') }}</dd>
        <dt class="font-medium">{{ $t('analytics.coverage') }}</dt>
        <dd>{{ $t('analytics.policyCoverage') }}</dd>
      </dl>
    </Spin>
  </Modal>
</template>
