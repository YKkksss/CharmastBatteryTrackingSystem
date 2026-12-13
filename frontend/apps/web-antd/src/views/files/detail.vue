<script lang="ts" setup>
import type { AuthorizedFileVersion, FileBrandGrant } from '#/api/core/files';

import { computed, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  Alert,
  Button,
  Card,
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
import { fileContentUrl, libraryApi } from '#/api/core/files';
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
const router = useRouter();
const { administrator, allows, allowsPage } = useStaffPermissions();
const id = computed(() => paramText(route.params.fileId) || undefined);
const detail = useCatalogLoad(id, libraryApi.detail);
const file = computed(() => detail.data.value);
const versionPage = ref(1);
const referencePage = ref(1);
const referencePageSize = ref(10);
const versionTrash = ref(false);
const referenceVersionOnly = ref(false);
const selectedVersion = ref<string>();
const tab = ref('versions');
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
  (_, signal) => libraryApi.categories(signal),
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
const categoryOptions = computed(() =>
  (categoryQuery.data.value?.items ?? []).map((category) => ({
    label: category.display_name,
    value: category.id,
  })),
);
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
  { title: $t('files.actions'), key: 'actions', width: 225 },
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
  tab.value = 'versions';
  actionError.value = '';
});
watch([versionId, referenceVersionOnly], () => {
  referencePage.value = 1;
});

function fileSize(bytes: number) {
  return bytes < 1024 ** 2
    ? `${(bytes / 1024).toFixed(1)} KiB`
    : `${(bytes / 1024 ** 2).toFixed(1)} MiB`;
}

function back() {
  void router.push({
    name:
      file.value?.trashed_at || route.query.trash === '1'
        ? 'FileLibraryTrash'
        : 'FileLibrary',
    query: { ...route.query, trash: undefined },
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
        action === 'purge' && !version ? back : reload,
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
    <Button class="mb-4" @click="back">{{ $t('files.back') }}</Button>
    <Alert v-if="error" class="mb-3" :message="error" type="error" show-icon>
      <template #action
        ><Button size="small" @click="reload">{{
          $t('catalog.reload')
        }}</Button></template
      >
    </Alert>
    <Skeleton v-if="detail.loading.value && !file" active />
    <template v-if="file">
      <header class="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 class="break-all text-[26px] font-semibold">
            {{ file.display_name }}
          </h1>
          <p class="mt-1 text-sm text-muted-foreground">
            {{
              [file.owner_brand_name, file.category_name]
                .filter(Boolean)
                .join(' · ')
            }}
          </p>
          <p class="mt-1 break-all font-mono text-xs text-muted-foreground">
            {{ file.id }}
          </p>
          <div v-if="file.models?.length" class="mt-2 flex flex-wrap gap-1">
            <Tag v-for="model in file.models" :key="model.id">{{
              model.brand_model
            }}</Tag>
          </div>
          <Tag v-if="file.trashed_at" class="mt-2" color="orange">{{
            $t('files.trash')
          }}</Tag>
        </div>
        <div class="flex flex-wrap gap-2">
          <Button v-if="canEdit" :disabled="busy" @click="openEdit">{{
            $t('files.edit')
          }}</Button>
          <Button
            v-if="administrator && !file.trashed_at"
            type="primary"
            :disabled="busy"
            @click="uploadOpen = true"
          >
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
            @click="bulkOpen = true"
          >
            {{ $t('files.bulkAttach') }}
          </Button>
          <Button
            v-if="administrator && !file.trashed_at"
            danger
            :disabled="busy"
            @click="confirmChange('trash')"
          >
            {{ $t('files.trashAction') }}
          </Button>
          <Button
            v-if="administrator && file.trashed_at"
            type="primary"
            :disabled="busy"
            @click="confirmChange('restore')"
          >
            {{ $t('files.restoreAction') }}
          </Button>
          <Button
            v-if="administrator && file.trashed_at"
            danger
            :disabled="
              busy ||
              !file.purge_after ||
              +new Date(file.purge_after) > Date.now()
            "
            @click="confirmChange('purge')"
          >
            {{ $t('files.purgeAction') }}
          </Button>
        </div>
      </header>

      <Card size="small">
        <Tabs v-model:active-key="tab">
          <TabPane key="versions" :tab="$t('files.versions')">
            <div v-if="administrator" class="mb-3 flex gap-2">
              <Button
                :type="versionTrash ? 'default' : 'primary'"
                @click="
                  versionTrash = false;
                  versionPage = 1;
                "
                >{{ $t('files.activeVersions') }}</Button
              >
              <Button
                :type="versionTrash ? 'primary' : 'default'"
                @click="
                  versionTrash = true;
                  versionPage = 1;
                "
                >{{ $t('files.trashedVersions') }}</Button
              >
            </div>
            <Table
              :columns="versionColumns"
              :data-source="versionQuery.data.value?.items ?? []"
              :pagination="false"
              :loading="versionQuery.loading.value"
              :scroll="{ x: 990 }"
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
                  <div class="break-all text-xs text-muted-foreground">
                    SHA-256 {{ record.sha256 }}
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
                  fileSize(record.byte_size)
                }}</template>
                <template v-else-if="column.key === 'time'">{{
                  displayTime(record.uploaded_at)
                }}</template>
                <div
                  v-else-if="column.key === 'actions'"
                  class="flex flex-wrap items-center gap-2"
                >
                  <template v-if="!file.trashed_at && !record.trashed_at">
                    <a
                      class="text-primary hover:underline"
                      :href="fileContentUrl(file.id, record.id)"
                      target="_blank"
                      rel="noopener noreferrer"
                      >{{ $t('files.preview') }}</a
                    >
                    <a
                      class="text-primary hover:underline"
                      :href="fileContentUrl(file.id, record.id, true)"
                      >{{ $t('files.download') }}</a
                    >
                    <Button
                      v-if="administrator"
                      type="link"
                      danger
                      size="small"
                      :disabled="busy"
                      @click="
                        confirmChange('trash', record as AuthorizedFileVersion)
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
                      :disabled="
                        busy ||
                        !record.purge_after ||
                        +new Date(record.purge_after) > Date.now()
                      "
                      @click="
                        confirmChange('purge', record as AuthorizedFileVersion)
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
              v-if="selectedRow && !selectedRow.trashed_at && !file.trashed_at"
              class="mt-4"
            >
              <img
                v-if="selectedRow.media_type.startsWith('image/')"
                :src="fileContentUrl(file.id, selectedRow.id)"
                :alt="file.display_name"
                class="mx-auto max-h-72 max-w-full object-contain"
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
                  brandOptions.find((brand) => brand.value === record.brand_id)
                    ?.label ?? record.brand_id
                }}</template>
                <div v-else-if="column.key === 'object'">
                  <strong>{{ record.display_name }}</strong>
                  <p class="break-all text-xs text-muted-foreground">
                    {{
                      kinds[record.kind] ? $t(kinds[record.kind]!) : record.kind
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
      </Card>
      <Modal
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
      <UploadDialog
        v-if="administrator"
        v-model:open="uploadOpen"
        :target-file="file"
        @saved="reload"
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
