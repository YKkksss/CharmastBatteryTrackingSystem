<script setup lang="ts">
import type {
  ManagementRequestType,
  ManagementSubmission,
} from '#/api/core/management-requests';

import type { BrandWorkspace } from '#/api/core/brands';

import { computed, ref } from 'vue';

import {
  Alert,
  Button,
  Checkbox,
  Form,
  FormItem,
  Input,
  Modal,
  Select,
} from 'ant-design-vue';

import { managementRequestsApi } from '#/api/core/management-requests';
import { getBrandApi } from '#/api/core/brands';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { $t } from '#/locales';

const props = defineProps<{
  brandOptions: { label: string; value: string }[];
  requestTypes: ManagementRequestType[];
  brand?: BrandWorkspace;
  preset?: ManagementSubmission;
  fixed?: boolean;
}>();
const emit = defineEmits<{ close: []; created: [id: string] }>();
const requestType = ref<ManagementRequestType | undefined>(props.fixed ? props.requestTypes[0] : undefined);
const brandId = ref<string | undefined>(props.brand?.id);
const code = ref('');
const name = ref(props.brand?.internal_name ?? '');
const description = ref(props.brand?.description ?? '');
const changeDescription = ref(false);
const targetLabel = ref('');
const currentDescription = ref('');
const proposedDescription = ref('');
const original = ref(props.brand);
const latest = ref<BrandWorkspace>();
function refreshBrand() {
  if (!latest.value) return;
  original.value = latest.value;
  name.value = latest.value.internal_name;
  description.value = latest.value.description ?? '';
  latest.value = undefined;
  error.value = '';
}
const reason = ref('');
const submitting = ref(false);
const error = ref('');
const options = computed(() =>
  props.requestTypes.map((value) => ({
    label: $t('management-requests.types.' + value),
    value,
  })),
);
const creatingBrand = computed(() => requestType.value === 'brand_create');
const updatingBrand = computed(() => requestType.value === 'brand_update');
const deletingBrand = computed(() => requestType.value === 'brand_delete');
const structuredBrandAction = computed(
  () => creatingBrand.value || updatingBrand.value || deletingBrand.value,
);
const needsBrand = computed(() => updatingBrand.value || deletingBrand.value);
const { TextArea } = Input;
let submission: { key: string; payload: string } | undefined;

function input(): ManagementSubmission | undefined {
  const request_type = requestType.value;
  const submittedReason = reason.value.trim();
  if (!request_type || !submittedReason) return;
  if (props.preset) return { ...props.preset, reason: submittedReason };
  if (request_type === 'brand_create') {
    if (!code.value.trim() || !name.value.trim()) return;
    return {
      brand: {
        code: code.value.trim(),
        description: description.value.trim(),
        internal_name: name.value.trim(),
      },
      reason: submittedReason,
      request_type,
    };
  }
  if (request_type === 'brand_update' || request_type === 'brand_delete') {
    if (!brandId.value) return;
    if (request_type === 'brand_delete')
      return { brand_id: brandId.value, target_version: original.value?.version, reason: submittedReason, request_type };
    const changes: { description?: null | string; internal_name?: string } = {};
    if (name.value.trim()) changes.internal_name = name.value.trim();
    if (changeDescription.value)
      changes.description = description.value.trim() || null;
    if (Object.keys(changes).length === 0) return;
    return {
      brand_id: brandId.value,
      target_version: original.value?.version,
      changes,
      reason: submittedReason,
      request_type,
    };
  }
  if (!targetLabel.value.trim() || !proposedDescription.value.trim()) return;
  return {
    brand_id: brandId.value,
    current_description: currentDescription.value.trim() || undefined,
    proposed_description: proposedDescription.value.trim(),
    reason: submittedReason,
    request_type,
    target_label: targetLabel.value.trim(),
  };
}

async function submit() {
  if (submitting.value || latest.value) return;
  const data = input();
  if (!data) {
    error.value = $t('management-requests.missingFields');
    return;
  }
  const payload = JSON.stringify(data);
  if (payload !== submission?.payload)
    submission = { key: crypto.randomUUID(), payload };
  error.value = '';
  submitting.value = true;
  try {
    const created = await managementRequestsApi.create(data, submission.key);
    emit('created', created.id);
  } catch (fault) {
    error.value = getApiMessage(fault, $t('management-requests.submitFailed'));
    if (getHttpStatus(fault) === 412 && original.value) {
      latest.value = await getBrandApi(original.value.id).catch(() => undefined);
    }
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <Modal
    centered
    :open="true"
    :title="$t(fixed ? 'management-requests.types.' + requestType : 'management-requests.newRequest')"
    :ok-text="$t('management-requests.submit')"
    :confirm-loading="submitting"
    :ok-button-props="{ disabled: !!latest }"
    :mask-closable="!submitting"
    :closable="!submitting"
    :cancel-text="$t('catalog.cancel')"
    @ok="submit"
    @cancel="!submitting && emit('close')"
  >
    <Alert v-if="error" class="mb-4" type="error" show-icon :message="error" />
    <div v-if="original && latest" class="mb-4">
      <p>{{ $t('management-requests.direct') }}</p>
      <table class="mb-3 w-full table-fixed break-all text-left">
        <thead><tr><th v-for="key in ['current','latest','proposed']" :key="key">{{ $t('management-requests.' + key) }}</th></tr></thead>
        <tbody>
          <tr><td>{{ original.internal_name }}</td><td>{{ latest.internal_name }}</td><td>{{ name }}</td></tr>
          <tr><td>{{ original.description }}</td><td>{{ latest.description }}</td><td>{{ changeDescription ? description : original.description }}</td></tr>
        </tbody>
      </table>
      <Button @click="refreshBrand">{{ $t('management-requests.reload') }}</Button>
      <Button v-if="updatingBrand" class="ml-2" @click="original = latest; latest = undefined; error = ''">{{ $t('management-requests.keep') }}</Button>
    </div>
    <Form layout="vertical" :disabled="submitting">
      <p v-if="preset && 'target_label' in preset" class="mb-4 break-all font-medium">{{ preset.target_label }} · {{ preset.proposed_description }}</p>
      <FormItem v-if="!fixed" :label="$t('management-requests.type')" required>
        <Select
          v-model:value="requestType"
          :options="options"
          :aria-label="$t('management-requests.type')"
        />
      </FormItem>
      <FormItem
        v-if="requestType && !creatingBrand && !preset"
        :label="$t('management-requests.brand')"
        :required="needsBrand"
      >
        <Select
          v-model:value="brandId"
          :disabled="!!brand"
          :options="brandOptions"
          :aria-label="$t('management-requests.brand')"
          allow-clear
        />
      </FormItem>
      <FormItem
        v-if="creatingBrand"
        :label="$t('management-requests.fields.code')"
        html-for="request-brand-code"
        required
      >
        <Input id="request-brand-code" v-model:value="code" :maxlength="64" />
      </FormItem>
      <FormItem
        v-if="creatingBrand || updatingBrand"
        :label="$t('management-requests.fields.internal_name')"
        html-for="request-brand-name"
        :required="creatingBrand"
      >
        <Input id="request-brand-name" v-model:value="name" :maxlength="120" />
      </FormItem>
      <FormItem v-if="updatingBrand">
        <Checkbox v-model:checked="changeDescription">{{
          $t('management-requests.changeDescription')
        }}</Checkbox>
      </FormItem>
      <FormItem
        v-if="creatingBrand || (updatingBrand && changeDescription)"
        :label="$t('management-requests.fields.description')"
        html-for="request-brand-description"
      >
        <TextArea
          id="request-brand-description"
          v-model:value="description"
          :rows="2"
          :maxlength="2000"
        />
      </FormItem>
      <template v-if="requestType && !structuredBrandAction && !preset">
        <FormItem
          :label="$t('management-requests.target')"
          html-for="request-target"
          required
        >
          <Input
            id="request-target"
            v-model:value="targetLabel"
            :maxlength="200"
          />
        </FormItem>
        <FormItem
          :label="$t('management-requests.current')"
          html-for="request-current"
        >
          <TextArea
            id="request-current"
            v-model:value="currentDescription"
            :rows="2"
            :maxlength="2000"
          />
        </FormItem>
        <FormItem
          :label="$t('management-requests.proposed')"
          html-for="request-proposal"
          required
        >
          <TextArea
            id="request-proposal"
            v-model:value="proposedDescription"
            :rows="2"
            :maxlength="2000"
          />
        </FormItem>
      </template>
      <FormItem
        :label="$t('management-requests.reason')"
        html-for="request-reason"
        required
        :extra="$t('management-requests.textHint')"
      >
        <TextArea
          id="request-reason"
          v-model:value="reason"
          :rows="3"
          :maxlength="2000"
        />
      </FormItem>
    </Form>
  </Modal>
</template>
