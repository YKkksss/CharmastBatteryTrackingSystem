<script lang="ts" setup>
import { Link2, RotateCw, X } from '@vben/icons';

import type { TableColumnsType } from 'ant-design-vue';

import type {
  BatchLegacyAlias,
  BatchLegacyAliasInput,
} from '#/api/core/catalog';

import { computed, h, onBeforeUnmount, ref, watch } from 'vue';

import {
  Alert,
  Button,
  Checkbox,
  Empty,
  Form,
  FormItem,
  Input,
  message,
  Modal,
  Select,
  Skeleton,
  Table,
  Tag,
  theme,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { getApiErrorCode, getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { $t } from '#/locales';

import CatalogPagination from './catalog-pagination.vue';
import { displayTime, useCatalogLoad } from './catalog-state';

const props = defineProps<{ batchId: string; brandId: string }>();
const { token } = theme.useToken();
const opened = ref(false);
const modalOpen = ref(false);
const submitting = ref(false);
const formError = ref('');
const versionChanged = ref(false);
const page = ref(1);
const pageSize = ref(20);
const pathOnly = ref(false);
const identityKeys = ref<string[]>([]);
const fields = ref({ evidenceRef: '', legacyUrl: '', reason: '' });
const dismissRegistration = useDialogDismiss({
  isDirty: () =>
    pathOnly.value ||
    identityKeys.value.length > 0 ||
    Object.values(fields.value).some((value) => value.trim()),
  isBusy: () => submitting.value,
  close: () => {
    modalOpen.value = false;
    resetForm();
  },
});
let submitController: AbortController | undefined;
let pendingRegistration: { payload: string; key: string } | undefined;

const target = computed(() =>
  opened.value ? ([props.brandId, props.batchId] as const) : undefined,
);
const listTarget = computed(() =>
  target.value
    ? ([...target.value, page.value, pageSize.value] as const)
    : undefined,
);
const {
  data: routeView,
  error: routeError,
  loading: routeLoading,
  reload: reloadRoute,
} = useCatalogLoad(target, ([brandId, batchId], signal) =>
  catalogApi.batchRoute(brandId, batchId, signal),
);
const {
  data: resultPage,
  error: listError,
  loading: listLoading,
  reload: reloadAliases,
} = useCatalogLoad(listTarget, ([brandId, batchId, current, size], signal) =>
  catalogApi.batchLegacyAliases(
    brandId,
    batchId,
    { page: current, page_size: size },
    signal,
  ),
);
const aliases = computed(() => resultPage.value?.items ?? []);
const { rowSelection } = usePageRowSelection(() => aliases.value);
const total = computed(() => resultPage.value?.total ?? 0);
const canSubmit = computed(
  () =>
    Boolean(routeView.value?.route_id) &&
    !routeLoading.value &&
    !routeError.value &&
    !submitting.value,
);
const columns = computed<TableColumnsType<BatchLegacyAlias>>(() => [
  {
    title: $t('catalog.legacyOriginalUrl'),
    dataIndex: 'original_url',
    key: 'original_url',
    width: 310,
  },
  { title: $t('catalog.legacyIdentityKeys'), key: 'identity_keys', width: 145 },
  {
    title: $t('catalog.legacyEvidenceRef'),
    dataIndex: 'evidence_ref',
    key: 'evidence_ref',
    width: 145,
  },
  {
    title: $t('catalog.legacyReason'),
    dataIndex: 'reason',
    key: 'reason',
    width: 180,
  },
  {
    title: $t('catalog.legacyRegisteredAt'),
    dataIndex: 'registered_at',
    key: 'registered_at',
    width: 140,
  },
  { title: $t('catalog.legacyStatus'), key: 'status', width: 90 },
]);

watch(opened, (value) => {
  if (!value) {
    submitController?.abort();
    submitController = undefined;
    submitting.value = false;
    modalOpen.value = false;
  }
});

watch(routeLoading, (loading) => {
  if (!loading && versionChanged.value && modalOpen.value) {
    formError.value = $t(
      routeError.value
        ? 'catalog.legacyVersionRefreshFailed'
        : 'catalog.legacyVersionRefreshed',
    );
  }
});

onBeforeUnmount(() => submitController?.abort());

function open() {
  page.value = 1;
  opened.value = true;
}

function resetForm() {
  fields.value = { evidenceRef: '', legacyUrl: '', reason: '' };
  identityKeys.value = [];
  pathOnly.value = false;
  formError.value = '';
  versionChanged.value = false;
}

function openForm() {
  if (!canSubmit.value) return;
  resetForm();
  modalOpen.value = true;
}

function paginate(current: number, size: number) {
  page.value = current;
  pageSize.value = size;
}

function idempotencyKey(payload: BatchLegacyAliasInput) {
  const serialized = JSON.stringify(payload);
  if (pendingRegistration?.payload !== serialized) {
    pendingRegistration = { payload: serialized, key: crypto.randomUUID() };
  }
  return pendingRegistration.key;
}

function validatedPayload(): BatchLegacyAliasInput | undefined {
  const keys = identityKeys.value.map((value) => value.trim()).filter(Boolean);
  const evidence = fields.value.evidenceRef.trim();
  const reason = fields.value.reason.trim();
  if (!fields.value.legacyUrl || !evidence || !reason) {
    formError.value = $t('catalog.legacyRequiredFields');
    return;
  }
  const payload: BatchLegacyAliasInput = {
    evidence_ref: evidence,
    legacy_url: fields.value.legacyUrl,
    reason,
  };
  if (pathOnly.value) payload.identity_keys = [];
  else if (keys.length) payload.identity_keys = keys;
  return payload;
}

async function submit() {
  if (!canSubmit.value || !routeView.value) return;
  formError.value = '';
  versionChanged.value = false;
  const payload = validatedPayload();
  if (!payload) return;
  const controller = new AbortController();
  submitController = controller;
  submitting.value = true;
  try {
    const result = await catalogApi.registerBatchLegacyAlias(
      props.brandId,
      props.batchId,
      payload,
      routeView.value.version,
      idempotencyKey(payload),
      controller.signal,
    );
    if (controller.signal.aborted || !routeView.value) return;
    routeView.value = { ...routeView.value, version: result.version };
    pendingRegistration = undefined;
    modalOpen.value = false;
    message.success($t('catalog.legacyRegistered'));
    if (page.value === 1) reloadAliases();
    else page.value = 1;
  } catch (reason) {
    if (controller.signal.aborted || getHttpStatus(reason) === 401) return;
    const status = getHttpStatus(reason);
    if (
      status !== undefined &&
      status >= 400 &&
      status < 500 &&
      status !== 408
    ) {
      pendingRegistration = undefined;
    }
    if (status === 412 || getApiErrorCode(reason) === 'VERSION_MISMATCH') {
      versionChanged.value = true;
      formError.value = $t('catalog.legacyVersionChanged');
      reloadRoute();
    } else {
      formError.value = getApiMessage(reason, $t('catalog.legacySubmitFailed'));
    }
  } finally {
    if (submitController === controller) {
      submitController = undefined;
      submitting.value = false;
    }
  }
}

defineExpose({ open });
</script>

<template>
  <Modal
    v-model:open="opened"
    :title="$t('catalog.legacyListTitle')"
    width="min(1100px, calc(100vw - 32px))"
    :body-style="{ maxHeight: '68dvh', overflowY: 'auto' }"
    :closable="!modalOpen"
    :keyboard="!modalOpen"
    :mask-closable="!modalOpen"
    centered
  >
    <template #footer>
      <Button :disabled="modalOpen" @click="opened = false"
        ><template #icon><X aria-hidden="true" class="size-4" /></template>
        {{ $t('catalog.cancel') }}
      </Button>
      <Button
        :disabled="modalOpen || !canSubmit"
        type="primary"
        @click="openForm"
        ><template #icon><Link2 aria-hidden="true" class="size-4" /></template>
        {{ $t('catalog.legacyRegister') }}
      </Button>
    </template>
    <div class="space-y-3">
      <Alert
        :description="$t('catalog.legacyRecordOnlyHint')"
        :message="$t('catalog.legacyRecordOnly')"
        show-icon
        type="info"
      />
      <Alert v-if="routeError" :message="routeError" show-icon type="error">
        <template #action>
          <Button size="small" @click="reloadRoute"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4"
            /></template>
            {{ $t('catalog.reload') }}
          </Button>
        </template>
      </Alert>
      <Alert v-else-if="listError" :message="listError" show-icon type="error">
        <template #action>
          <Button size="small" @click="reloadAliases"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4"
            /></template>
            {{ $t('catalog.reload') }}
          </Button>
        </template>
      </Alert>
      <Skeleton
        v-if="routeLoading || (listLoading && !aliases.length)"
        active
      />
      <template v-else>
        <Table
          class="catalog-table"
          :columns="columns"
          :row-selection="rowSelection"
          :data-source="aliases"
          :loading="{ spinning: listLoading, delay: 100 }"
          :pagination="false"
          :scroll="{ x: 1000 }"
          row-key="id"
          size="small"
        >
          <template #emptyText>
            <Empty
              :description="$t('catalog.legacyListEmpty')"
              :image="Empty.PRESENTED_IMAGE_SIMPLE"
            />
          </template>
          <template #bodyCell="{ column, record }">
            <span
              v-if="column.key === 'original_url'"
              class="block break-all font-mono text-xs"
            >
              {{ record.original_url }}
            </span>
            <template v-else-if="column.key === 'identity_keys'">
              <div
                v-if="record.identity_keys.length"
                class="flex flex-wrap justify-center gap-1"
              >
                <Tag v-for="key in record.identity_keys" :key="key" class="m-0">
                  {{ key }}
                </Tag>
              </div>
              <span v-else class="text-xs text-muted-foreground">
                {{ $t('catalog.legacyPathOnly') }}
              </span>
            </template>
            <span v-else-if="column.key === 'evidence_ref'" class="break-all">
              {{ record.evidence_ref }}
            </span>
            <span
              v-else-if="column.key === 'reason'"
              class="whitespace-pre-wrap break-words"
            >
              {{ record.reason }}
            </span>
            <span v-else-if="column.key === 'registered_at'">
              {{ displayTime(record.registered_at) }}
            </span>
            <Tag v-else-if="column.key === 'status'" color="blue">
              {{ $t('catalog.legacyStatusRegistered') }}
            </Tag>
          </template>
        </Table>
        <CatalogPagination
          :current="page"
          :page-size="pageSize"
          :total="total"
          @change="paginate"
        />
      </template>
    </div>
  </Modal>

  <Modal
    :open="modalOpen"
    :cancel-button-props="{
      disabled: submitting,
      icon: h(X, { class: 'size-4' }),
    }"
    :cancel-text="$t('catalog.cancel')"
    :closable="!submitting"
    :confirm-loading="submitting"
    :keyboard="!submitting"
    :mask-closable="!submitting"
    :ok-button-props="{
      disabled: !canSubmit,
      icon: h(Link2, { class: 'size-4' }),
    }"
    :ok-text="$t('catalog.legacyRegister')"
    :title="$t('catalog.legacyRegisterTitle')"
    :width="'min(640px, calc(100vw - 32px))'"
    :body-style="{ maxHeight: '68dvh', overflowY: 'auto' }"
    :z-index="token.zIndexPopupBase + 1"
    centered
    @cancel="dismissRegistration"
    @ok="submit"
  >
    <p class="mb-3 text-sm text-muted-foreground">
      {{ $t('catalog.legacyFormHint') }}
    </p>
    <Alert
      v-if="formError"
      class="mb-3"
      :message="formError"
      show-icon
      :type="versionChanged ? 'warning' : 'error'"
    >
      <template v-if="versionChanged && routeError" #action>
        <Button :loading="routeLoading" size="small" @click="reloadRoute"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4"
          /></template>
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </Alert>
    <Form
      :disabled="submitting"
      class="dialog-form-fields"
      layout="vertical"
      @finish="submit"
    >
      <FormItem
        :extra="$t('catalog.legacyUrlHint')"
        html-for="legacy-url"
        :label="$t('catalog.legacyOriginalUrl')"
        required
      >
        <Input
          id="legacy-url"
          v-model:value="fields.legacyUrl"
          autocomplete="off"
          :maxlength="2048"
          placeholder="https://..."
          spellcheck="false"
        />
      </FormItem>
      <FormItem
        html-for="legacy-evidence"
        :label="$t('catalog.legacyEvidenceRef')"
        required
      >
        <Input
          id="legacy-evidence"
          v-model:value="fields.evidenceRef"
          :maxlength="200"
          :placeholder="$t('catalog.legacyEvidencePlaceholder')"
        />
      </FormItem>
      <FormItem
        html-for="legacy-reason"
        :label="$t('catalog.legacyReason')"
        required
      >
        <Input.TextArea
          id="legacy-reason"
          v-model:value="fields.reason"
          :maxlength="500"
          :placeholder="$t('catalog.legacyReasonPlaceholder')"
          :rows="3"
        />
      </FormItem>
      <FormItem
        :extra="$t('catalog.legacyIdentityKeysHint')"
        :label="$t('catalog.legacyIdentityKeys')"
      >
        <Select
          v-model:value="identityKeys"
          :aria-label="$t('catalog.legacyIdentityKeys')"
          :disabled="pathOnly"
          mode="tags"
          :placeholder="$t('catalog.legacyIdentityKeysPlaceholder')"
          :token-separators="[',', '，']"
        />
      </FormItem>
      <FormItem :extra="$t('catalog.legacyPathOnlyHint')">
        <Checkbox v-model:checked="pathOnly">
          {{ $t('catalog.legacyPathOnly') }}
        </Checkbox>
      </FormItem>
    </Form>
  </Modal>
</template>
