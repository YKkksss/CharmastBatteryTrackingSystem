<script lang="ts" setup>
import type { AuthorizedFileVersion, FileBrandGrant } from '#/api/core/files';

import { usePendingRequests } from '../management-requests/use-pending';
import RequestDialog from '../management-requests/create-dialog.vue';
import {
  ArrowLeft,
  Copy,
  Download,
  Eye,
  Link2,
  SquarePen,
  Trash2,
  Undo2,
  Upload,
  History,
} from '@vben/icons';
import FileBadge from './file-badge.vue';
import { canPurge, formatSize } from './file-display';
import { useMediaQuery } from '@vueuse/core';
import { computed, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  Alert,
  Button,
  message,
  Segmented,
  Tooltip,
  Form,
  FormItem,
  Input,
  Modal,
  Select,
  Skeleton,
  Table,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { getBrandOptionsApi } from '#/api/core/brands';
import {
  activeFileCategories,
  fileContentUrl,
  libraryApi,
} from '#/api/core/files';
import { getApiMessage } from '#/api/request';
import StaffPage from '#/components/staff-page.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import {
  displayTime,
  paramText,
  useCatalogLoad,
} from '../catalog/catalog-state';
import BulkAttachDialog from './bulk-attach-dialog.vue';
import FileModelSelect from './file-model-select.vue';
import UploadDialog from './upload-dialog.vue';

const route = useRoute();
const compact = useMediaQuery('(max-width: 1199px)');
const router = useRouter();
const { administrator, allows, allowsPage } = useStaffPermissions();
const id = computed(() => paramText(route.params.fileId) || undefined);
const detail = useCatalogLoad(id, libraryApi.detail);
const { targets, refresh: refreshPending } = usePendingRequests();
const recycle = ref<AuthorizedFileVersion | 'file'>();
const file = computed(() => detail.data.value);
const versionPage = ref(1);
const referencePage = ref(1);
const referencePageSize = ref(10);
const versionTrash = ref(false);
const referenceVersionOnly = ref(false);
const selectedVersion = ref<string>();
const tab = ref(route.query.tab === 'references' ? 'references' : 'versions');
const versionMode = computed(() => [
  { label: $t('files.activeVersions'), value: 'active' },
  { label: $t('files.trashedVersions'), value: 'trash' },
]);
function setMode(mode: string | number) {
  versionTrash.value = mode === 'trash';
  versionPage.value = 1;
  selectedVersion.value = undefined;
}
async function copyValue(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    message.success($t('files.copied'));
  } catch {
    message.info($t('files.copyManually'));
  }
}
const editOpen = ref(false);
const uploadOpen = ref(false);
const grantOpen = ref(false);
const bulkOpen = ref(false);
const busy = ref(false);
const actionError = ref('');
const edit = reactive({
  category_id: '',
  display_name: '',
  model_ids: [] as string[],
  owner_brand_id: undefined as string | undefined,
});
const grant = reactive({
  brand_id: undefined as string | undefined,
  reason: '',
});
const versionId = computed(
  () => selectedVersion.value ?? file.value?.current_version.id,
);
const versionQuery = useCatalogLoad(
  computed(() =>
    id.value
      ? { id: id.value, page: versionPage.value, trashed: versionTrash.value }
      : undefined,
  ),
  ({ id, page, trashed }, signal) =>
    libraryApi.versions(id, { page, trashed }, signal),
);
const referenceQuery = useCatalogLoad(
  computed(() =>
    tab.value === 'references' && id.value
      ? {
          id: id.value,
          page: referencePage.value,
          page_size: referencePageSize.value,
          version_id: referenceVersionOnly.value ? versionId.value : undefined,
        }
      : undefined,
  ),
  ({ id, page, page_size, version_id }, signal) =>
    libraryApi.references(id, { page, page_size, version_id }, signal),
);
const grantQuery = useCatalogLoad(
  computed(() =>
    tab.value === 'grants' && id.value && versionId.value
      ? { id: id.value, versionId: versionId.value }
      : undefined,
  ),
  (query, signal) => libraryApi.grants(query.id, query.versionId, signal),
);
const categoryQuery = useCatalogLoad(
  computed(() => editOpen.value || undefined),
  (_, signal) => activeFileCategories(signal),
);
const brandQuery = useCatalogLoad(
  computed(
    () =>
      tab.value === 'references' ||
      tab.value === 'grants' ||
      editOpen.value ||
      undefined,
  ),
  async (_, signal) => {
    const items = [];
    for (let page = 1; ; page += 1) {
      const result = await getBrandOptionsApi(page, signal);
      items.push(...result.items);
      if (!result.items.length || items.length >= result.total) return items;
    }
  },
);
const brandOptions = computed(() =>
  (brandQuery.data.value ?? []).map((brand) => ({
    label: brand.internal_name,
    value: brand.id,
    disabled: brand.status !== 'active',
  })),
);
const categoryOptions = computed(() => categoryQuery.data.value ?? []);
const authorizeOptions = computed(() => {
  const existing = new Set(
    (grantQuery.data.value?.items ?? []).map((item) => item.brand_id),
  );
  return brandOptions.value.filter(
    (brand) =>
      !existing.has(brand.value) && brand.value !== file.value?.owner_brand_id,
  );
});
const error = computed(
  () =>
    actionError.value ||
    detail.error.value ||
    (tab.value === 'versions'
      ? versionQuery.error.value
      : tab.value === 'references'
        ? referenceQuery.error.value
        : grantQuery.error.value),
);
const selectedRow = computed(
  () =>
    versionQuery.data.value?.items.find(
      (item) => item.id === versionId.value,
    ) ??
    (file.value?.current_version.id === versionId.value
      ? file.value?.current_version
      : undefined),
);
const canEdit = computed(
  () =>
    (administrator.value || allows('file.upload')) && !file.value?.trashed_at,
);
const stages = ['draft', 'current', 'history'] as const;
const kinds: Record<string, string> = {
  batch: 'files.referenceBatch',
  brand_template: 'files.referenceTemplate',
  model: 'files.referenceModel',
  model_default: 'files.referenceModel',
  model_qr: 'files.referenceQr',
  product_template: 'files.referenceTemplate',
  variant_default: 'files.referenceModel',
};

const versionColumns = computed(() => [
  { title: $t('files.version'), key: 'version', width: 128 },
  { title: $t('files.name'), key: 'name' },
  { title: $t('files.size'), key: 'size', width: 100 },
  { title: $t('files.uploader'), dataIndex: 'uploaded_by_name', width: 128 },
  { title: $t('files.when'), key: 'time', width: 165 },
  { title: $t('files.actions'), key: 'actions', width: 260 },
]);
const referenceColumns = computed(() => [
  { title: $t('files.brand'), key: 'brand', width: 150 },
  { title: $t('files.referenceObject'), key: 'object' },
  { title: $t('files.referenceStage'), key: 'stage', width: 145 },
  { title: $t('files.version'), key: 'version', width: 170 },
]);
const grantColumns = computed(() => [
  { title: $t('files.brand'), dataIndex: 'brand_name', width: 160 },
  { title: $t('files.reason'), dataIndex: 'reason' },
  { title: $t('files.actions'), key: 'actions', width: 120 },
]);

watch(id, () => {
  versionPage.value = 1;
  referencePage.value = 1;
  versionTrash.value = false;
  selectedVersion.value = undefined;
  tab.value = route.query.tab === 'references' ? 'references' : 'versions';
  actionError.value = '';
});
watch([versionId, referenceVersionOnly], () => {
  referencePage.value = 1;
});

function back() {
  void router.push({
    name:
      file.value?.trashed_at || route.query.trash === '1'
        ? 'FileLibraryTrash'
        : 'FileLibrary',
    query: { ...route.query, trash: undefined, tab: undefined },
  });
}

function reload() {
  detail.reload();
  versionQuery.reload();
  referenceQuery.reload();
  grantQuery.reload();
}

function openEdit() {
  if (!file.value) return;
  edit.category_id = file.value.category_id;
  edit.display_name = file.value.display_name;
  edit.model_ids = (file.value.models ?? []).map((item) => item.id);
  edit.owner_brand_id = file.value.owner_brand_id ?? undefined;
  editOpen.value = true;
}

async function run(operation: () => Promise<unknown>, completed = reload) {
  if (busy.value) return;
  busy.value = true;
  actionError.value = '';
  try {
    await operation();
    completed();
  } catch (reason) {
    actionError.value = getApiMessage(reason, $t('files.uploadFailed'));
  } finally {
    busy.value = false;
  }
}

function saveEdit() {
  const current = file.value;
  if (!current || !edit.display_name.trim() || !edit.category_id) return;
  return run(
    () =>
      libraryApi.updateFile(
        current.id,
        {
          ...edit,
          display_name: edit.display_name.trim(),
          owner_brand_id: edit.owner_brand_id ?? null,
        },
        current.version,
      ),
    () => {
      editOpen.value = false;
      reload();
    },
  );
}

function confirmChange(
  action: 'purge' | 'restore' | 'trash',
  version?: AuthorizedFileVersion,
) {
  const current = file.value;
  if (!current) return;
  Modal.confirm({
    title: $t(`files.${action}Confirm`),
    content: version?.original_filename ?? current.display_name,
    okText: $t(`files.${action}Action`),
    okType: action === 'restore' ? 'primary' : 'danger',
    cancelText: $t('files.cancel'),
    onOk: () =>
      run(
        () => libraryApi[action](current.id, current.version, version?.id),
        action === 'purge' && !version
          ? back
          : () => {
              selectedVersion.value = undefined;
              reload();
            },
      ),
  });
}

function openGrant() {
  grant.brand_id = undefined;
  grant.reason = '';
  grantOpen.value = true;
}

function saveGrant() {
  const fileId = id.value;
  const version = versionId.value;
  const brand = grant.brand_id;
  if (!fileId || !version || !brand || !grant.reason.trim()) return;
  return run(
    () =>
      libraryApi.grantVersion(fileId, version, {
        brand_id: brand,
        reason: grant.reason.trim(),
      }),
    () => {
      grantOpen.value = false;
      grantQuery.reload();
    },
  );
}

function revoke(authorized: FileBrandGrant) {
  const fileId = id.value;
  const version = versionId.value;
  if (!fileId || !version) return;
  Modal.confirm({
    title: $t('files.revokeConfirm'),
    content: authorized.brand_name,
    okType: 'danger',
    onOk: () =>
      run(
        () => libraryApi.revokeGrant(fileId, version, authorized.id),
        grantQuery.reload,
      ),
  });
}
</script>

<template>
  <StaffPage>
    <Button type="text" class="mb-4 !px-0" @click="back"
      ><template #icon><ArrowLeft class="size-4" /></template
      >{{
        $t(
          file?.trashed_at || route.query.trash === '1'
            ? 'files.backToTrash'
            : 'files.back',
        )
      }}</Button
    >
    <Alert v-if="error" class="mb-3" :message="error" type="error" show-icon>
      <template #action
        ><Button size="small" @click="reload">{{
          $t('catalog.reload')
        }}</Button></template
      >
    </Alert>
    <Skeleton v-if="detail.loading.value && !file" active />
    <template v-if="file">
      <div class="file-panel">
        <header class="file-head">
          <div class="file-title">
            <FileBadge
              :type="file.current_version.media_type"
              class="!text-sm"
            />
            <div class="min-w-0">
              <h1 class="break-all text-[21px] font-semibold">
                {{ file.display_name }}
              </h1>
              <div class="mt-2 flex items-center flex-wrap gap-2">
                <Tag color="blue" class="!m-0">{{ file.category_name }}</Tag>
                <Tag v-if="file.trashed_at" color="orange">{{
                  $t('files.trash')
                }}</Tag>
                <span class="text-sm text-muted-foreground">{{
                  file.owner_brand_name || $t('files.noBrand')
                }}</span>
                <Tag v-for="model in file.models" :key="model.id">{{
                  model.brand_model
                }}</Tag>
              </div>
            </div>
          </div>
          <div class="file-tools">
            <Button
              v-if="canEdit"
              class="toned modify"
              :disabled="busy"
              @click="openEdit"
              ><template #icon><SquarePen class="size-4" /></template
              >{{ $t('files.edit') }}</Button
            >
            <Button
              v-if="administrator && allows('file.upload') && !file.trashed_at"
              type="primary"
              :disabled="busy"
              @click="uploadOpen = true"
              ><template #icon><Upload class="size-4" /></template>
              {{ $t('files.uploadVersion') }}
            </Button>
            <Button
              v-if="
                allowsPage('page.batches') &&
                allows('batch.attachments.edit') &&
                selectedRow &&
                !selectedRow.trashed_at &&
                !file.trashed_at
              "
              :disabled="busy"
              class="toned classify"
              @click="bulkOpen = true"
              ><template #icon><Link2 class="size-4" /></template>
              {{ $t('files.bulkAttach') }}
            </Button>
            <Button
              v-if="!file.trashed_at"
              danger
              :disabled="busy || targets.has(file.id)"
              class="toned remove"
              @click="
                administrator ? confirmChange('trash') : (recycle = 'file')
              "
              ><template #icon><Trash2 class="size-4" /></template>
              {{
                $t(
                  targets.has(file.id)
                    ? 'management-requests.pending'
                    : 'files.trashAction',
                )
              }}
            </Button>
            <Button
              v-if="administrator && file.trashed_at"
              type="primary"
              :disabled="busy"
              @click="confirmChange('restore')"
              ><template #icon><Undo2 class="size-4" /></template>
              {{ $t('files.restoreAction') }}
            </Button>
            <Button
              v-if="administrator && file.trashed_at"
              danger
              :disabled="busy || !canPurge(file.purge_after)"
              @click="confirmChange('purge')"
              ><template #icon><Trash2 class="size-4" /></template>
              {{ $t('files.purgeAction') }}
            </Button>
          </div>
        </header>

        <dl class="metadata">
          <div>
            <dt>{{ $t('files.version') }}</dt>
            <dd>
              {{
                file.current_version.version_label ||
                'V' + file.current_version.version_no
              }}
            </dd>
          </div>
          <div>
            <dt>{{ $t('files.size') }}</dt>
            <dd>{{ formatSize(file.current_version.byte_size) }}</dd>
          </div>
          <div>
            <dt>{{ $t('files.uploader') }}</dt>
            <dd>{{ file.current_version.uploaded_by_name }}</dd>
          </div>
          <div>
            <dt>
              {{ $t(file.trashed_at ? 'files.retainedUntil' : 'files.when') }}
            </dt>
            <dd>
              {{
                displayTime(
                  file.purge_after || file.current_version.uploaded_at,
                )
              }}
            </dd>
          </div>
          <div class="id-field">
            <dt>{{ $t('files.fileId') }}</dt>
            <dd class="flex gap-2 items-center">
              <span class="font-mono text-xs text-muted-foreground break-all">{{
                file.id
              }}</span>
              <Tooltip :title="$t('files.fileId')"
                ><Button
                  type="text"
                  size="small"
                  :aria-label="$t('files.fileId')"
                  @click="copyValue(file.id)"
                  ><Copy class="size-4" /></Button
              ></Tooltip>
            </dd>
          </div>
        </dl>
        <section class="tabs-area">
          <Tabs v-model:active-key="tab">
            <TabPane key="versions" :tab="$t('files.versions')">
              <div
                v-if="administrator"
                class="mb-4 flex flex-wrap items-center justify-between gap-3"
              >
                <Segmented
                  :options="versionMode"
                  :value="versionTrash ? 'trash' : 'active'"
                  @change="setMode"
                />
                <span
                  class="inline-flex items-center gap-2 text-sm text-muted-foreground"
                  ><History class="size-4" />{{ $t('files.selectedVersion') }} ·
                  {{
                    selectedRow?.version_label ||
                    'V' +
                      (selectedRow?.version_no ??
                        file.current_version.version_no)
                  }}</span
                >
              </div>
              <Table
                :columns="versionColumns"
                :data-source="versionQuery.data.value?.items ?? []"
                :pagination="false"
                :loading="versionQuery.loading.value"
                :class="{ 'stacked-files': compact }"
                :show-header="!compact"
                :scroll="{ x: compact ? '100%' : 990 }"
                row-key="id"
              >
                <template #bodyCell="{ column, record }">
                  <Button
                    v-if="column.key === 'version'"
                    type="link"
                    class="!px-0"
                    @click="selectedVersion = record.id"
                  >
                    {{ record.version_label || `V${record.version_no}` }}
                    <Tag v-if="record.id === versionId" class="ml-1">{{
                      $t('files.selectedVersion')
                    }}</Tag>
                  </Button>
                  <div v-else-if="column.key === 'name'">
                    <div class="break-all">{{ record.original_filename }}</div>
                    <div class="hash">
                      <Tooltip :title="record.sha256"
                        ><span class="truncate"
                          >SHA-256 {{ record.sha256 }}</span
                        ></Tooltip
                      >
                      <Tooltip :title="$t('files.copyHash')"
                        ><Button
                          type="text"
                          size="small"
                          :aria-label="$t('files.copyHash')"
                          @click="copyValue(record.sha256)"
                          ><Copy class="size-3.5" /></Button
                      ></Tooltip>
                    </div>
                    <div
                      v-if="record.purge_after"
                      class="text-xs text-muted-foreground"
                    >
                      {{ $t('files.retainedUntil') }}
                      {{ displayTime(record.purge_after) }}
                    </div>
                  </div>
                  <template v-else-if="column.key === 'size'">{{
                    formatSize(record.byte_size)
                  }}</template>
                  <template
                    v-else-if="
                      compact && column.dataIndex === 'uploaded_by_name'
                    "
                    >{{ $t('files.uploader') }} ·
                    {{ record.uploaded_by_name }}</template
                  >
                  <template v-else-if="column.key === 'time'"
                    >{{ compact ? $t('files.when') + ' · ' : ''
                    }}{{ displayTime(record.uploaded_at) }}</template
                  >
                  <div
                    v-else-if="column.key === 'actions'"
                    class="flex flex-wrap justify-center items-center gap-2"
                  >
                    <template v-if="!file.trashed_at && !record.trashed_at">
                      <a
                        class="inline-flex items-center gap-1 text-primary hover:underline"
                        :href="fileContentUrl(file.id, record.id)"
                        target="_blank"
                        rel="noopener noreferrer"
                        ><Eye class="size-4" />{{ $t('files.preview') }}</a
                      >
                      <a
                        class="inline-flex items-center gap-1 text-primary hover:underline"
                        :href="fileContentUrl(file.id, record.id, true)"
                        ><Download class="size-4" />{{
                          $t('files.download')
                        }}</a
                      >
                      <Button
                        type="link"
                        danger
                        size="small"
                        :disabled="
                          busy || targets.has(file.id) || targets.has(record.id)
                        "
                        @click="
                          administrator
                            ? confirmChange(
                                'trash',
                                record as AuthorizedFileVersion,
                              )
                            : (recycle = record as AuthorizedFileVersion)
                        "
                        >{{ $t('files.trashAction') }}</Button
                      >
                    </template>
                    <template
                      v-else-if="
                        administrator && record.trashed_at && !file.trashed_at
                      "
                    >
                      <Button
                        type="link"
                        size="small"
                        :disabled="busy"
                        @click="
                          confirmChange(
                            'restore',
                            record as AuthorizedFileVersion,
                          )
                        "
                        >{{ $t('files.restoreAction') }}</Button
                      >
                      <Button
                        type="link"
                        size="small"
                        danger
                        :disabled="busy || !canPurge(record.purge_after)"
                        @click="
                          confirmChange(
                            'purge',
                            record as AuthorizedFileVersion,
                          )
                        "
                        >{{ $t('files.purgeAction') }}</Button
                      >
                    </template>
                  </div>
                </template>
              </Table>
              <CatalogPagination
                v-if="(versionQuery.data.value?.total ?? 0) > 10"
                :current="versionPage"
                :page-size="10"
                :total="versionQuery.data.value?.total ?? 0"
                @change="(page) => (versionPage = page)"
              />
              <div
                v-if="
                  !versionTrash &&
                  selectedRow &&
                  !selectedRow.trashed_at &&
                  !file.trashed_at
                "
                class="mt-4 bg-muted/40 rounded-md"
              >
                <img
                  v-if="selectedRow.media_type.startsWith('image/')"
                  :src="fileContentUrl(file.id, selectedRow.id)"
                  :alt="file.display_name"
                  class="mx-auto max-h-80 max-w-full rounded-md object-contain"
                />
              </div>
            </TabPane>
            <TabPane key="references" :tab="$t('files.references')">
              <div class="mb-3 flex flex-wrap gap-2">
                <Tag v-for="stage in stages" :key="stage"
                  >{{ $t(`files.stage.${stage}`) }} ·
                  {{ referenceQuery.data.value?.counts[stage] ?? 0 }}</Tag
                >
                <Button
                  size="small"
                  :type="referenceVersionOnly ? 'primary' : 'default'"
                  @click="referenceVersionOnly = !referenceVersionOnly"
                  >{{ $t('files.onlySelectedVersion') }}</Button
                >
              </div>
              <Table
                :columns="referenceColumns"
                :data-source="referenceQuery.data.value?.items ?? []"
                :pagination="false"
                :loading="referenceQuery.loading.value"
                :scroll="{ x: 670 }"
                :row-key="
                  (item) =>
                    [
                      item.kind,
                      item.stage,
                      item.source_id,
                      item.file_version_id,
                    ].join('/')
                "
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.key === 'brand'">{{
                    brandOptions.find(
                      (brand) => brand.value === record.brand_id,
                    )?.label ?? record.brand_id
                  }}</template>
                  <div v-else-if="column.key === 'object'">
                    <strong>{{ record.display_name }}</strong>
                    <p class="break-all text-xs text-muted-foreground">
                      {{
                        kinds[record.kind]
                          ? $t(kinds[record.kind]!)
                          : record.kind
                      }}
                      · {{ record.object_id }}
                    </p>
                  </div>
                  <Tag v-else-if="column.key === 'stage'">{{
                    $t(`files.stage.${record.stage}`)
                  }}</Tag>
                  <div
                    v-else-if="column.key === 'version'"
                    class="break-all text-xs"
                  >
                    {{ record.file_version_id }}
                  </div>
                </template>
              </Table>
              <CatalogPagination
                v-if="referenceQuery.data.value"
                :current="referencePage"
                :page-size="referencePageSize"
                :total="referenceQuery.data.value.total"
                @change="
                  (page, size) => {
                    referencePage = page;
                    referencePageSize = size;
                  }
                "
              />
            </TabPane>
            <TabPane key="grants" :tab="$t('files.grants')">
              <div class="mb-3 flex items-center justify-between gap-2">
                <span class="break-all text-sm text-muted-foreground">{{
                  selectedRow?.version_label ||
                  (selectedRow ? `V${selectedRow.version_no}` : versionId)
                }}</span>
                <Button
                  v-if="
                    administrator &&
                    selectedRow &&
                    !selectedRow.trashed_at &&
                    !file.trashed_at
                  "
                  type="primary"
                  @click="openGrant"
                  >{{ $t('files.authorize') }}</Button
                >
              </div>
              <Table
                :columns="grantColumns"
                :data-source="grantQuery.data.value?.items ?? []"
                :pagination="false"
                :loading="grantQuery.loading.value"
                row-key="id"
              >
                <template #bodyCell="{ column, record }">
                  <Button
                    v-if="
                      column.key === 'actions' &&
                      administrator &&
                      record.brand_id !== file.owner_brand_id
                    "
                    type="link"
                    danger
                    :disabled="busy"
                    @click="revoke(record as FileBrandGrant)"
                    >{{ $t('files.revoke') }}</Button
                  >
                </template>
              </Table>
            </TabPane>
          </Tabs>
        </section>
      </div>
      <Modal
        centered
        v-model:open="editOpen"
        :title="$t('files.edit')"
        :ok-text="$t('files.save')"
        :confirm-loading="busy"
        :mask-closable="!busy"
        @ok="saveEdit"
      >
        <Alert
          v-if="actionError"
          :message="actionError"
          class="mb-3"
          type="error"
          show-icon
        />
        <Form layout="vertical" :disabled="busy">
          <FormItem :label="$t('files.displayName')" required
            ><Input v-model:value="edit.display_name" :maxlength="160"
          /></FormItem>
          <FormItem :label="$t('files.category')" required
            ><Select
              v-model:value="edit.category_id"
              :options="categoryOptions"
          /></FormItem>
          <FormItem :label="$t('files.optionalBrand')">
            <Select
              v-model:value="edit.owner_brand_id"
              :options="brandOptions"
              option-filter-prop="label"
              allow-clear
              show-search
            />
          </FormItem>
          <FormItem :label="$t('files.optionalModels')"
            ><FileModelSelect
              v-model="edit.model_ids"
              :selected="file.models"
              multiple
          /></FormItem>
        </Form>
      </Modal>
      <Modal
        centered
        v-model:open="grantOpen"
        :title="$t('files.authorize')"
        :ok-text="$t('files.authorize')"
        :confirm-loading="busy"
        :mask-closable="!busy"
        @ok="saveGrant"
      >
        <Alert
          v-if="actionError"
          :message="actionError"
          class="mb-3"
          type="error"
          show-icon
        />
        <Form layout="vertical" :disabled="busy">
          <FormItem :label="$t('files.brand')" required
            ><Select v-model:value="grant.brand_id" :options="authorizeOptions"
          /></FormItem>
          <FormItem :label="$t('files.reason')" required
            ><Input v-model:value="grant.reason" :maxlength="500"
          /></FormItem>
        </Form>
      </Modal>
      <RequestDialog
        v-if="recycle && !administrator"
        fixed
        :brand-options="[]"
        :request-types="['formal_delete']"
        :preset="{
          request_type: 'formal_delete',
          brand_id: file.owner_brand_id ?? undefined,
          target_id: recycle === 'file' ? file.id : recycle.id,
          target_kind: recycle === 'file' ? 'file' : 'file_version',
          target_version: file.version,
          target_label: file.display_name.slice(0, 200),
          proposed_description:
            $t('files.trashAction') +
            (recycle === 'file' ? '' : ' V' + recycle.version_no),
          reason: '',
        }"
        @created="
          recycle = undefined;
          refreshPending();
          message.success($t('management-requests.sent'));
        "
        @close="recycle = undefined"
      />
      <UploadDialog
        v-if="administrator && allows('file.upload')"
        v-model:open="uploadOpen"
        :target-file="file"
        @saved="
          setMode('active');
          reload();
        "
      />
      <BulkAttachDialog
        v-if="versionId"
        v-model:open="bulkOpen"
        :file-id="file.id"
        :display-name="file.display_name"
        :version-id="versionId"
        @saved="referenceQuery.reload"
      />
    </template>
  </StaffPage>
</template>
<style scoped src="./file-actions.css"></style>
<style scoped>
.file-panel {
  background: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  overflow: hidden;
  --space: 24px;
}
.file-head,
.file-title {
  display: flex;
  align-items: center;
  gap: 16px;
}
.file-head {
  flex-wrap: wrap;
  justify-content: space-between;
  padding: var(--space);
}
.file-title {
  flex: 1 1 280px;
  min-width: 0;
}
.metadata {
  margin: 0;
  display: grid;
  grid-template-columns: 0.75fr 0.9fr 1.1fr 1.4fr 2fr;
  padding: 18px var(--space);
  gap: 16px;
  background: color-mix(in srgb, hsl(var(--primary)) 4%, hsl(var(--card)));
  border-block: 1px solid hsl(var(--border));
}
.metadata > div {
  min-width: 0;
}
dt {
  font-size: 13px;
  color: hsl(var(--muted-foreground));
}
dd {
  margin: 5px 0 0;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.tabs-area {
  padding: 4px var(--space) var(--space);
}
.tabs-area :deep(.ant-tabs-tab) {
  font-size: 15px;
  padding: 15px 0;
}
.hash {
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: monospace;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}
.hash span {
  max-width: 185px;
}
@media (width<1180px) {
  .metadata {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
  .id-field {
    grid-column: 1/-1;
  }
}
@media (width<740px) {
  .metadata {
    grid-template-columns: 1fr 1.5fr;
  }
  .file-panel {
    --space: 16px;
  }
  .file-head {
    align-items: stretch;
  }
  .tabs-area :deep(.ant-tabs-tab) {
    font-size: 14px;
  }
  .tabs-area :deep(.ant-tabs-tab + .ant-tabs-tab) {
    margin-left: 16px;
  }
}
</style>
