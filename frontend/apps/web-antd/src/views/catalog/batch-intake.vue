<script setup lang="ts">
import type { TableColumnsType } from 'ant-design-vue';

import type {
  BatchIntakeInput,
  BatchIntakeResult,
  BatchIntakeRun,
} from '#/api/core/batch-intake';

import { computed, h, nextTick, ref, shallowRef, watch } from 'vue';
import { RouterLink, useRoute } from 'vue-router';

import {
  ArrowLeft,
  Check,
  ClipboardPaste,
  Download,
  Eye,
  LocateFixed,
  Plus,
  RotateCw,
  SquareCheckBig,
  SquarePen,
  Trash2,
  X,
} from '@vben/icons';

import {
  Alert,
  AutoComplete,
  Button,
  Input,
  Modal,
  Select,
  Table,
  Tag,
} from 'ant-design-vue';

import { batchIntakeApi } from '#/api/core/batch-intake';
import { getApiErrorCode, getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { useBatchIntakeChoices } from './batch-intake-choices';
import {
  intakeRowLimit,
  parseBatchIntakePaste,
  saveCsv,
} from './batch-intake-format';
import CatalogPage from './catalog-page.vue';
import CatalogPagination from './catalog-pagination.vue';
import { batchListBackLocation, useCatalogBrand } from './catalog-state';

const route = useRoute();
const { allows } = useStaffPermissions();
const { brand, brandError, brandLoading, reloadBrands } =
  useCatalogBrand('CatalogBatches');
const allowed = computed(() => allows('batch.import', 'batch.create'));
const brandId = computed(() =>
  allowed.value && brand.value?.status === 'active'
    ? brand.value.id
    : undefined,
);
const choices = useBatchIntakeChoices(brandId);
const {
  colors,
  colorErrors,
  modelChoices,
  optionError,
  ownerChoices,
  ownersLoading,
} = choices;
const rows = ref<BatchIntakeInput[]>([blankRow(1)]);
const run = shallowRef<BatchIntakeRun>();
const results = shallowRef<BatchIntakeResult[]>([]);
const error = ref('');
const resultsError = ref('');
const resultsLoading = ref(false);
const validating = ref(false);
const confirming = ref(false);
const downloading = ref(false);
const stale = ref(false);
const pasteOpen = ref(false);
const pasteText = ref('');
const pasteError = ref('');
const dismissPaste = useDialogDismiss({
  isDirty: () => Boolean(pasteText.value.trim()),
  close: () => {
    pasteOpen.value = false;
    pasteText.value = '';
    pasteError.value = '';
  },
});
const page = ref(1);
const size = ref(20);
let nextRow = 2;
let validateRequest: { hash: string; key: string } | undefined;
let confirmRequest: { id: string; key: string } | undefined;

const available = computed(() => {
  if (brandError.value) return brandError.value;
  if (!allowed.value) return $t('batch-intake.adminOnly');
  return brand.value?.status === 'archived'
    ? $t('batch-intake.brandArchived')
    : '';
});
const listLocation = computed(() => batchListBackLocation(route));
const step = computed(() =>
  !run.value ? 0 : run.value.status === 'succeeded' ? 2 : 1,
);
const stepName = computed(
  () => (['input', 'check', 'save'] as const)[step.value],
);
const stepTitles = computed(() => [
  $t('batch-intake.input'),
  $t('batch-intake.check'),
  $t('batch-intake.save'),
]);
const canConfirm = computed(() => {
  const current = run.value;
  return (
    current?.status === 'ready' &&
    current.summary.total > 0 &&
    current.summary.valid === current.summary.total &&
    results.value.length === current.summary.total &&
    !stale.value &&
    !resultsLoading.value &&
    !resultsError.value
  );
});
const canContinueEditing = computed(
  () => !confirming.value && (!confirmRequest || stale.value),
);
const usage = computed(() => [
  { label: $t('catalog.production'), value: 'production' },
  { label: $t('catalog.test'), value: 'test' },
]);
const formColumns = computed<TableColumnsType<BatchIntakeInput>>(() => [
  { dataIndex: 'row_no', title: $t('batch-intake.row'), width: 56 },
  { key: 'brand', title: $t('catalog.brand'), width: 94 },
  { key: 'model_key', title: $t('batch-intake.model'), width: 148 },
  { key: 'color_key', title: $t('catalog.color'), width: 120 },
  { key: 'manufacture_month', title: $t('catalog.batchMonth'), width: 100 },
  { key: 'batch_code', title: $t('catalog.batchCode'), width: 135 },
  { key: 'usage_class', title: $t('batch-intake.usage'), width: 92 },
  { key: 'owner_id', title: $t('catalog.batchOwner'), width: 136 },
  { key: 'actions', title: $t('catalog.operations'), width: 64 },
]);
const resultColumns = computed<TableColumnsType<BatchIntakeResult>>(() => [
  { dataIndex: 'source_row', title: $t('batch-intake.row'), width: 70 },
  { key: 'batch_code', title: $t('catalog.batchCode'), width: 190 },
  { key: 'outcome', title: $t('batch-intake.outcome'), width: 110 },
  { key: 'issues', title: $t('batch-intake.issues'), width: 320 },
  { key: 'actions', title: $t('catalog.operations'), width: 142 },
]);
const problemRows = computed(() =>
  results.value.filter((item) => item.issues.length > 0),
);
const visibleRows = computed(() =>
  rows.value.slice((page.value - 1) * size.value, page.value * size.value),
);
const visibleResults = computed(() =>
  results.value.slice((page.value - 1) * size.value, page.value * size.value),
);

const { rowSelection: formSelection } = usePageRowSelection(
  () => visibleRows.value,
);
const { rowSelection: resultSelection } = usePageRowSelection(
  () => visibleResults.value,
);
watch(
  brandId,
  () => {
    rows.value = [blankRow(1)];
    nextRow = 2;
    pasteOpen.value = false;
    validating.value = false;
    confirming.value = false;
    validateRequest = undefined;
    clearRun();
  },
  { flush: 'sync' },
);

function blankRow(row: number): BatchIntakeInput {
  return {
    batch_code: '',
    color_key: '',
    manufacture_month: '',
    model_key: '',
    row_no: row,
    usage_class: 'production',
  };
}

function changePage(current: number, pageSize: number) {
  page.value = current;
  size.value = pageSize;
}

function addRow() {
  if (rows.value.length >= intakeRowLimit) return;
  const row = nextRow++;
  rows.value = [...rows.value, blankRow(row)];
  void focusRow(row);
}

function removeRow(row: number) {
  rows.value = rows.value.filter((item) => item.row_no !== row);
  if (!rows.value.length) rows.value = [blankRow(nextRow++)];
  page.value = Math.min(page.value, Math.ceil(rows.value.length / size.value));
}

function optionMatches(
  input: string,
  option?: { label?: unknown; value?: unknown },
) {
  const query = input.toLowerCase();
  return String(option?.label ?? option?.value ?? '')
    .toLowerCase()
    .includes(query);
}

function setModel(record: BatchIntakeInput, value: string) {
  if (record.model_key === value) return;
  record.model_key = value;
  record.color_key = '';
}

function showPaste() {
  pasteText.value = '';
  pasteError.value = '';
  pasteOpen.value = true;
}

function pasteRows() {
  const parsed = parseBatchIntakePaste(pasteText.value);
  if ('error' in parsed) {
    pasteError.value = $t(`batch-intake.pasteErrors.${parsed.error}`);
    return;
  }
  const hasEntries =
    rows.value.length > 1 ||
    rows.value.some(
      (item) =>
        item.batch_code ||
        item.model_key ||
        item.color_key ||
        item.manufacture_month ||
        item.owner_id ||
        item.usage_class !== 'production',
    );
  const existing = hasEntries ? rows.value : [];
  if (existing.length + parsed.rows.length > intakeRowLimit) {
    pasteError.value = $t('batch-intake.pasteErrors.limit');
    return;
  }
  if (!existing.length) nextRow = 1;
  const appended = parsed.rows.map((item) => ({
    ...item,
    row_no: item.row_no + nextRow - 1,
  }));
  nextRow = appended.at(-1)!.row_no + 1;
  rows.value = [...existing, ...appended];
  pasteOpen.value = false;
  void focusRow(appended[0]!.row_no);
}

function rowElement(record: BatchIntakeInput) {
  return { id: `intake-row-${record.row_no}` };
}

async function focusRow(row: number) {
  const index = rows.value.findIndex((item) => item.row_no === row);
  if (index < 0) return;
  page.value = Math.floor(index / size.value) + 1;
  await nextTick();
  const element = document.querySelector(`#intake-row-${row}`);
  element?.scrollIntoView({ block: 'nearest' });
  element
    ?.querySelector<HTMLInputElement>('input:not([type="checkbox"])')
    ?.focus();
}

function clearRun() {
  run.value = undefined;
  results.value = [];
  resultsError.value = '';
  resultsLoading.value = false;
  error.value = '';
  stale.value = false;
  page.value = 1;
  confirmRequest = undefined;
}

function editRows(row?: number) {
  if (!canContinueEditing.value) return;
  validateRequest = undefined;
  clearRun();
  if (row !== undefined) void focusRow(row);
}

async function downloadTemplate() {
  downloading.value = true;
  error.value = '';
  try {
    saveCsv('batch-intake-v1.csv', await batchIntakeApi.template());
  } catch (reason) {
    error.value = getApiMessage(reason, $t('batch-intake.templateFailed'));
  } finally {
    downloading.value = false;
  }
}

async function loadResults() {
  const current = run.value;
  if (!current) return;
  resultsError.value = '';
  resultsLoading.value = true;
  try {
    const data = await batchIntakeApi.rows(current.id);
    if (run.value === current) results.value = data.items;
  } catch (reason) {
    if (run.value === current)
      resultsError.value = getApiMessage(reason, $t('catalog.loadFailed'));
  } finally {
    if (run.value === current) resultsLoading.value = false;
  }
}

async function validateRows() {
  const id = brandId.value;
  if (!id || validating.value || !rows.value.length) return;
  validating.value = true;
  error.value = '';
  const payload = rows.value.map((row) => ({ ...row }));
  const hash = JSON.stringify(payload);
  if (validateRequest?.hash !== hash)
    validateRequest = { hash, key: crypto.randomUUID() };
  const request = validateRequest;
  try {
    const checked = await batchIntakeApi.validate(id, payload, request.key);
    if (validateRequest !== request) return;
    run.value = checked;
    page.value = 1;
    await loadResults();
  } catch (reason) {
    if (validateRequest === request)
      error.value = getApiMessage(reason, $t('batch-intake.checkFailed'));
  } finally {
    if (validateRequest === request) validating.value = false;
  }
}

async function confirmDrafts() {
  const current = run.value;
  if (!current || confirming.value || !canConfirm.value) return;
  confirming.value = true;
  error.value = '';
  if (confirmRequest?.id !== current.id)
    confirmRequest = { id: current.id, key: crypto.randomUUID() };
  try {
    const confirmed = await batchIntakeApi.confirm(current, confirmRequest.key);
    if (run.value !== current) return;
    run.value = confirmed;
    page.value = 1;
    results.value = [];
    await loadResults();
  } catch (reason) {
    if (run.value !== current) return;
    const code = getApiErrorCode(reason);
    const status = getHttpStatus(reason);
    stale.value =
      status === 412 || (status === 409 && code !== 'IDEMPOTENCY_IN_PROGRESS');
    if (
      !stale.value &&
      status !== undefined &&
      status < 500 &&
      status !== 408 &&
      status !== 409
    ) {
      confirmRequest = undefined;
    }
    error.value = stale.value
      ? $t('batch-intake.recheck')
      : getApiMessage(reason, $t('batch-intake.confirmFailed'));
  } finally {
    if (run.value?.id === current.id) confirming.value = false;
  }
}

function downloadErrors() {
  const rows = problemRows.value.flatMap((item) =>
    item.issues.map((issue) => [
      String(item.source_row),
      item.batch_code,
      issue.field,
      issue.code,
      issue.message,
    ]),
  );
  saveCsv('batch-intake-errors.csv', [
    ['source_row', 'batch_code', 'field', 'code', 'message'],
    ...rows,
  ]);
}

function outcome(result: BatchIntakeResult['outcome']) {
  if (result === 'applied')
    return { color: 'green', title: $t('batch-intake.created') };
  if (result === 'duplicate')
    return { color: 'orange', title: $t('batch-intake.duplicate') };
  if (result === 'invalid')
    return { color: 'red', title: $t('batch-intake.invalid') };
  return { color: 'blue', title: $t('batch-intake.valid') };
}

function batchLocation(id: string) {
  return {
    name: 'CatalogBatch',
    params: {
      brandKey: brand.value?.code ?? route.params.brandKey,
      batchId: id,
    },
    query: route.query,
  };
}
</script>

<template>
  <CatalogPage
    :brand-error="available"
    :brand-id="brandId"
    :brand-loading="brandLoading"
    :brand-options="[]"
    :description="$t(`batch-intake.descriptions.${stepName}`)"
    :title="$t(`batch-intake.titles.${stepName}`)"
    @retry="reloadBrands"
  >
    <template #actions>
      <template v-if="brandId && !run">
        <Button
          :disabled="validating"
          :loading="downloading"
          @click="downloadTemplate"
          ><template #icon
            ><Download aria-hidden="true" class="size-4"
          /></template>
          {{ $t('batch-intake.downloadTemplate') }}
        </Button>
        <Button :disabled="validating" @click="showPaste"
          ><template #icon
            ><ClipboardPaste aria-hidden="true" class="size-4" /></template
          >{{ $t('batch-intake.paste') }}</Button
        >
        <Button :loading="validating" type="primary" @click="validateRows"
          ><template #icon
            ><SquareCheckBig aria-hidden="true" class="size-4" /></template
          >{{ $t('batch-intake.validate') }}</Button
        >
      </template>
      <template v-else-if="step === 1">
        <Button :disabled="!canContinueEditing" @click="editRows()"
          ><template #icon
            ><SquarePen aria-hidden="true" class="size-4" /></template
          >{{ $t('batch-intake.edit') }}</Button
        >
        <Button
          :disabled="!problemRows.length || confirming"
          @click="downloadErrors"
          ><template #icon
            ><Download aria-hidden="true" class="size-4" /></template
          >{{ $t('batch-intake.downloadErrors') }}</Button
        >
        <Button
          :disabled="!canConfirm"
          :loading="confirming"
          type="primary"
          @click="confirmDrafts"
          ><template #icon
            ><Check aria-hidden="true" class="size-4"
          /></template>
          {{ $t('batch-intake.confirm') }}
        </Button>
      </template>
      <RouterLink
        v-if="!confirming && (step !== 1 || canContinueEditing)"
        :to="listLocation"
      >
        <Button
          :disabled="validating"
          :type="step === 2 ? 'primary' : 'default'"
          ><template #icon
            ><ArrowLeft aria-hidden="true" class="size-4" /></template
          >{{ $t('batch-intake.backToList') }}</Button
        >
      </RouterLink>
    </template>

    <div
      class="mb-4 grid grid-cols-3 gap-3 rounded-lg border border-border bg-card p-4"
    >
      <div
        v-for="(title, index) in stepTitles"
        :key="title"
        :aria-current="step === index ? 'step' : undefined"
        :class="step === index ? 'bg-primary/10 text-primary' : 'bg-muted/65'"
        class="rounded-lg px-3 py-2.5"
      >
        <span
          class="mb-1 inline-grid size-6 place-items-center rounded bg-card text-xs"
          >{{ index + 1 }}</span
        >
        <div class="font-semibold">{{ title }}</div>
      </div>
    </div>

    <Alert v-if="error" class="mb-4" :message="error" show-icon type="error" />
    <template v-if="!run">
      <Alert
        v-if="optionError"
        class="mb-4"
        :message="optionError"
        show-icon
        type="warning"
      >
        <template #action>
          <Button size="small" @click="choices.reloadChoices"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          >
        </template>
      </Alert>
      <div class="overflow-hidden rounded-lg border border-border bg-card">
        <Table
          class="catalog-table intake-table"
          :columns="formColumns"
          :custom-row="rowElement"
          :row-selection="formSelection"
          :data-source="visibleRows"
          :pagination="false"
          :scroll="{ x: 945 }"
          row-key="row_no"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'brand'">{{
              brand?.internal_name
            }}</template>
            <AutoComplete
              v-else-if="column.key === 'model_key'"
              class="w-full"
              :aria-label="$t('batch-intake.model')"
              :disabled="validating"
              :filter-option="optionMatches"
              :options="modelChoices"
              :dropdown-match-select-width="false"
              :placeholder="$t('batch-intake.modelKey')"
              :value="record.model_key"
              @change="
                (value) =>
                  setModel(record as BatchIntakeInput, String(value ?? ''))
              "
            />
            <AutoComplete
              v-else-if="column.key === 'color_key'"
              v-model:value="record.color_key"
              class="w-full"
              :aria-label="$t('catalog.color')"
              :disabled="validating"
              :filter-option="optionMatches"
              :not-found-content="
                colorErrors.get(record.model_key) ||
                (choices.loadingColors.has(record.model_key)
                  ? $t('batch-intake.loadingOptions')
                  : $t('catalog.noOptions'))
              "
              :options="colors.get(record.model_key) ?? []"
              :placeholder="$t('batch-intake.colorKey')"
              @focus="choices.loadColors(record.model_key)"
            />
            <Input
              v-else-if="column.key === 'manufacture_month'"
              v-model:value="record.manufacture_month"
              :aria-label="$t('catalog.batchMonth')"
              :disabled="validating"
              placeholder="YYYY-MM"
            />
            <Input
              v-else-if="column.key === 'batch_code'"
              v-model:value="record.batch_code"
              :aria-label="$t('catalog.batchCode')"
              :disabled="validating"
            />
            <Select
              v-else-if="column.key === 'usage_class'"
              v-model:value="record.usage_class"
              class="w-full"
              :aria-label="$t('batch-intake.usage')"
              :disabled="validating"
              :options="usage"
            />
            <Select
              v-else-if="column.key === 'owner_id'"
              v-model:value="record.owner_id"
              class="w-full"
              :aria-label="$t('catalog.batchOwner')"
              :disabled="validating"
              :loading="ownersLoading"
              :options="ownerChoices"
              :placeholder="$t('batch-intake.optional')"
              allow-clear
              option-filter-prop="label"
              show-search
            />
            <Button
              v-else-if="column.key === 'actions'"
              :aria-label="$t('batch-intake.removeRow', { row: record.row_no })"
              :disabled="validating"
              danger
              size="small"
              type="link"
              @click="removeRow(record.row_no)"
              ><template #icon
                ><Trash2 aria-hidden="true" class="size-4" /></template
              >{{ $t('batch-intake.remove') }}</Button
            >
          </template>
        </Table>
        <CatalogPagination
          :current="page"
          :page-size="size"
          :total="rows.length"
          @change="changePage"
        />
        <div class="flex items-center gap-3 border-t border-border px-4 py-3">
          <Button
            :disabled="rows.length >= intakeRowLimit || validating"
            @click="addRow"
            ><template #icon
              ><Plus aria-hidden="true" class="size-4" /></template
            >{{ $t('batch-intake.add') }}</Button
          >
          <span class="text-sm text-muted-foreground">{{
            $t('batch-intake.limit', { max: intakeRowLimit })
          }}</span>
        </div>
      </div>

      <section class="mt-4 rounded-lg border border-border bg-card px-4 py-4">
        <h2 class="mb-2 font-semibold">{{ $t('batch-intake.workflow') }}</h2>
        <div class="grid grid-cols-2 gap-x-4 gap-y-2">
          <p>{{ $t('batch-intake.inputHint') }}</p>
          <p>{{ $t('batch-intake.draftHint') }}</p>
        </div>
      </section>
    </template>

    <template v-else>
      <Alert
        v-if="resultsError"
        class="mb-4"
        :message="resultsError"
        show-icon
        type="error"
      >
        <template #action>
          <Button size="small" @click="loadResults"
            ><template #icon
              ><RotateCw aria-hidden="true" class="size-4" /></template
            >{{ $t('catalog.reload') }}</Button
          >
        </template>
      </Alert>
      <div class="overflow-hidden rounded-lg border border-border bg-card">
        <Table
          class="catalog-table intake-table"
          :columns="resultColumns"
          :row-selection="resultSelection"
          :data-source="visibleResults"
          :loading="resultsLoading"
          :pagination="false"
          :scroll="{ x: 825 }"
          row-key="source_row"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'batch_code'">
              <div>{{ record.batch_code || '—' }}</div>
              <span
                v-if="record.model_name"
                class="text-xs text-muted-foreground"
              >
                {{
                  [record.model_name, record.color_name]
                    .filter(Boolean)
                    .join(' / ')
                }}
              </span>
            </template>
            <Tag
              v-else-if="column.key === 'outcome'"
              :color="outcome(record.outcome).color"
              >{{ outcome(record.outcome).title }}</Tag
            >
            <template v-else-if="column.key === 'issues'">
              <ul v-if="record.issues.length" class="space-y-1">
                <li v-for="(issue, index) in record.issues" :key="index">
                  {{ issue.message }}
                </li>
              </ul>
              <span v-else>—</span>
            </template>
            <div
              v-else-if="column.key === 'actions'"
              class="flex flex-wrap justify-center gap-x-3 gap-y-1"
            >
              <Button
                v-if="step === 1"
                :disabled="!canContinueEditing"
                class="!p-0"
                size="small"
                type="link"
                @click="editRows(record.source_row)"
                ><template #icon
                  ><LocateFixed aria-hidden="true" class="size-4"
                /></template>
                {{ $t('batch-intake.locate') }}
              </Button>
              <RouterLink
                v-if="record.batch_id || record.existing_batch_id"
                class="inline-flex items-center gap-1.5 text-primary"
                :target="record.existing_batch_id ? '_blank' : undefined"
                :to="
                  batchLocation(record.batch_id ?? record.existing_batch_id!)
                "
              >
                <Eye aria-hidden="true" class="size-4" />
                {{
                  $t(
                    record.batch_id
                      ? 'batch-intake.openDraft'
                      : 'batch-intake.openExisting',
                  )
                }}
              </RouterLink>
            </div>
          </template>
        </Table>
        <CatalogPagination
          :current="page"
          :page-size="size"
          :total="results.length"
          @change="changePage"
        />
      </div>
      <section class="mt-4 rounded-lg border border-border bg-card px-4 py-4">
        <h2 class="mb-2 font-semibold">
          {{ $t(step === 2 ? 'batch-intake.result' : 'batch-intake.summary') }}
        </h2>
        <dl class="grid grid-cols-3 gap-x-4 gap-y-2">
          <div
            v-for="key in ['valid', 'duplicates', 'invalid', 'total'] as const"
            :key="key"
            class="flex gap-2"
          >
            <dt>{{ $t(`batch-intake.summaryFields.${key}`) }}</dt>
            <dd class="font-semibold tabular-nums">{{ run.summary[key] }}</dd>
          </div>
          <div v-if="step === 1" class="flex gap-2">
            <dt>{{ $t('batch-intake.version') }}</dt>
            <dd class="font-semibold">{{ run.version }}</dd>
          </div>
          <div v-else class="flex gap-2">
            <dt>{{ $t('batch-intake.created') }}</dt>
            <dd class="font-semibold">{{ run.summary.processed }}</dd>
          </div>
        </dl>
      </section>
      <section
        v-if="step === 1"
        class="mt-4 rounded-lg border border-border bg-card px-4 py-4"
      >
        <h2 class="mb-2 font-semibold">{{ $t('batch-intake.next') }}</h2>
        <p>{{ $t('batch-intake.checkHint') }}</p>
      </section>
    </template>
  </CatalogPage>

  <Modal
    :open="pasteOpen"
    :cancel-button-props="{ icon: h(X, { class: 'size-4' }) }"
    :cancel-text="$t('catalog.cancel')"
    :ok-button-props="{ icon: h(Plus, { class: 'size-4' }) }"
    :ok-text="$t('batch-intake.pasteAdd')"
    :title="$t('batch-intake.paste')"
    @cancel="dismissPaste"
    @ok="pasteRows"
  >
    <p class="mb-3 text-sm text-muted-foreground">
      {{ $t('batch-intake.pasteHint') }}
    </p>
    <Input.TextArea
      v-model:value="pasteText"
      :aria-label="$t('batch-intake.paste')"
      :rows="8"
      placeholder="model_key,color_key,manufacture_month,batch_code,usage_class,owner_id"
    />
    <Alert
      v-if="pasteError"
      class="mt-3"
      :message="pasteError"
      show-icon
      type="error"
    />
  </Modal>
</template>

<style scoped>
:deep(.intake-table .ant-table-cell) {
  padding-inline: 8px;
}

:deep(.intake-table .ant-table-row .ant-input),
:deep(.intake-table .ant-table-row .ant-select-selection-search-input) {
  text-align: center;
}
</style>
