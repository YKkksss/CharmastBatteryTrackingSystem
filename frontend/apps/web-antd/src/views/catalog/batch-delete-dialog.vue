<script lang="ts" setup>
import { computed, h, onBeforeUnmount, ref, watch } from 'vue';

import { Eye, RotateCw, Trash2, X } from '@vben/icons';
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  DescriptionsItem,
  FormItem,
  Input,
  message,
  Modal,
  Skeleton,
} from 'ant-design-vue';

import {
  confirmBatchDeletion,
  readBatchDeletion,
} from '#/api/core/batch-deletion';
import { getApiErrorCode, getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useCatalogLoad } from './catalog-state';

import { managementRequestsApi } from '#/api/core/management-requests';
import { useStaffPermissions } from '#/composables/use-staff-permissions';

const { administrator } = useStaffPermissions();
const props = defineProps<{ batchId: string; brandId: string }>();
const emit = defineEmits<{ deleted: [] }>();
const visible = defineModel<boolean>('open', { required: true });
const reason = ref('');
const affirmed = ref(false);
const saving = ref(false);
const showAddress = ref(false);
const actionError = ref('');
const refreshRequired = ref(false);
const text = computed(() => reason.value.trim());
const dismiss = useDialogDismiss({
  isDirty: () => Boolean(text.value) || affirmed.value,
  isBusy: () => saving.value,
  close: () => {
    visible.value = false;
    reason.value = '';
    affirmed.value = false;
  },
});
const resource = computed(() =>
  visible.value ? ([props.brandId, props.batchId] as const) : undefined,
);
const {
  data: preview,
  error: loadError,
  loading,
  reload,
} = useCatalogLoad(resource, ([brand, batch], signal) =>
  readBatchDeletion(brand, batch, signal),
);
const fields = computed(() => {
  const item = preview.value?.batch;
  return item
    ? [
        { title: 'catalog.brand', value: item.brand_name },
        { title: 'catalog.brandModel', value: item.brand_model },
        { title: 'catalog.color', value: item.color_name },
        { title: 'catalog.batchMonth', value: item.manufacture_month },
        { title: 'catalog.batchCode', value: item.batch_code },
        { title: 'catalog.usage', value: $t(`catalog.${item.usage_class}`) },
      ]
    : [];
});
const permitted = computed(
  () =>
    preview.value?.eligible &&
    !loading.value &&
    !loadError.value &&
    !saving.value,
);

let request: AbortController | undefined;
let pending: { key: string; reason: string } | undefined;

watch(visible, (value) => {
  if (!value) return;
  reason.value = '';
  affirmed.value = false;
  showAddress.value = false;
  actionError.value = '';
  refreshRequired.value = false;
});
onBeforeUnmount(() => request?.abort());

async function submit() {
  const current = preview.value;
  if (!current || !permitted.value || !affirmed.value || !text.value) return;
  if (pending?.reason !== text.value) {
    pending = { key: crypto.randomUUID(), reason: text.value };
  }

  const controller = new AbortController();
  request = controller;
  saving.value = true;
  actionError.value = '';
  refreshRequired.value = false;
  try {
    if (!administrator.value) {
      await managementRequestsApi.create({
        brand_id: props.brandId, target_id: props.batchId, target_kind: 'batch',
        request_type: 'formal_delete', target_version: current.version,
        target_label: current.batch.batch_code, proposed_description: $t('batch-deletion.execute'),
        reason: text.value,
      }, pending.key);
      pending = undefined;
      visible.value = false;
      message.success($t('management-requests.sent'));
      return;
    }
    await confirmBatchDeletion(
      props.brandId,
      props.batchId,
      current.version,
      text.value,
      pending.key,
      controller.signal,
    );
    if (controller.signal.aborted) return;
    pending = undefined;
    visible.value = false;
    message.success($t('batch-deletion.removed'));
    emit('deleted');
  } catch (failure) {
    if (controller.signal.aborted) return;
    if (getHttpStatus(failure) === 412) {
      refreshRequired.value = true;
      affirmed.value = false;
      reload();
    } else {
      actionError.value = getApiMessage(failure, $t('batch-deletion.failed'));
      if (getApiErrorCode(failure) === 'BATCH_DELETE_PROTECTED') {
        affirmed.value = false;
        reload();
      }
    }
  } finally {
    saving.value = false;
    request = undefined;
  }
}
</script>

<template>
  <Modal
    :open="visible"
    :cancel-button-props="{ disabled: saving, icon: h(X, { class: 'size-4' }) }"
    :cancel-text="$t('catalog.cancel')"
    :closable="!saving"
    :confirm-loading="saving"
    :keyboard="!saving"
    :mask-closable="!saving"
    :ok-button-props="{
      danger: true,
      disabled: !permitted || !affirmed || !text,
      icon: h(Trash2, { class: 'size-4' }),
    }"
    :ok-text="$t(administrator ? 'batch-deletion.execute' : 'management-requests.submit')"
    :title="$t('batch-deletion.title')"
    :width="620"
    @cancel="dismiss"
    @ok="submit"
  >
    <Skeleton v-if="loading" active />
    <Alert v-else-if="loadError" :message="loadError" show-icon type="error">
      <template #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <div v-else-if="preview" class="space-y-4">
      <Alert
        :message="
          $t(
            preview.blocker
              ? `batch-deletion.${preview.blocker}`
              : 'batch-deletion.eligible',
          )
        "
        show-icon
        :type="preview.eligible ? 'warning' : 'error'"
      />
      <section class="rounded-lg border border-border px-4 py-3">
        <h3 class="mb-2 font-semibold">{{ $t('batch-deletion.target') }}</h3>
        <Descriptions :column="2" size="small">
          <DescriptionsItem
            v-for="field in fields"
            :key="field.title"
            :label="$t(field.title)"
          >
            {{ field.value }}
          </DescriptionsItem>
          <DescriptionsItem
            v-if="preview.batch.canonical_url"
            :label="$t('batch-deletion.address')"
          >
            <Button type="link" size="small" @click="showAddress = !showAddress"
              ><template #icon
                ><Eye aria-hidden="true" class="size-4"
              /></template>
              {{ $t('batch-deletion.showAddress') }}
            </Button>
          </DescriptionsItem>
        </Descriptions>
        <div
          v-if="showAddress && preview.batch.canonical_url"
          class="break-all font-mono text-xs"
        >
          {{ preview.batch.canonical_url }}
        </div>
        <p
          v-if="preview.eligible && preview.has_reserved_address"
          class="mt-2 text-muted-foreground"
        >
          {{ $t('batch-deletion.retainAddress') }}
        </p>
      </section>
      <Alert
        v-if="refreshRequired"
        :message="$t('batch-deletion.stale')"
        show-icon
        type="warning"
      />
      <Alert v-if="actionError" :message="actionError" show-icon type="error" />
      <div v-if="preview.eligible">
        <FormItem
          :label="$t('batch-deletion.reason')"
          html-for="test-batch-deletion-reason"
          required
        >
          <Input.TextArea
            id="test-batch-deletion-reason"
            v-model:value="reason"
            :disabled="saving"
            :maxlength="500"
            :rows="3"
            show-count
          />
        </FormItem>
        <Checkbox v-model:checked="affirmed" :disabled="saving">
          {{ $t('batch-deletion.confirm') }}
        </Checkbox>
      </div>
    </div>
  </Modal>
</template>
