<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type {
  MemberQuery,
  MemberRole,
  MemberStatus,
  TeamMember,
} from '#/api/core/members';

import { computed, reactive, ref, shallowRef, useTemplateRef } from 'vue';

import {
  Check,
  Crown,
  Eraser,
  LockKeyhole,
  Plus,
  RotateCw,
  Search,
  Settings,
  SquarePen,
} from '@vben/icons';

import {
  Alert,
  Button,
  Empty,
  Input,
  Select,
  Skeleton,
  Table,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { listMembers } from '#/api/core/members';
import StaffPage from '#/components/staff-page.vue';
import { usePageRowSelection } from '#/composables/use-page-row-selection';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import CatalogPagination from '../catalog/catalog-pagination.vue';
import {
  displayTime,
  useCatalogLoad,
  useTableSearch,
} from '../catalog/catalog-state';
import CreateMemberDialog from './create-member-dialog.vue';
import { memberInvitationsEnabled } from '#/api/core/platform';
import InviteStaff from './invite-staff.vue';
import MemberAccountDialog from './member-account-dialog.vue';
import MemberPermissionsDialog from './member-permissions-dialog.vue';
import { useMemberAccess } from './use-member-access';

const { administrator: canManage } = useStaffPermissions();
const { canManageMember } = useMemberAccess();
const activeTab = ref('members');
const editor = useTemplateRef('editor');
const authorization = useTemplateRef('authorization');
const account = useTemplateRef('account');
const filters = reactive<{
  role: MemberRole | undefined;
  search: string;
  status: MemberStatus | undefined;
}>({
  role: undefined,
  search: '',
  status: undefined,
});
const query = shallowRef<MemberQuery>({ page: 1, page_size: 20 });
const { data, error, loading, reload } = useCatalogLoad(
  computed(() => (canManage.value ? query.value : undefined)),
  listMembers,
);
const { apply, schedule } = useTableSearch(applyFilters);
const editorSearch = ref('');
const editorTerm = ref('');
const selectedEditor = shallowRef<TeamMember>();
const { schedule: scheduleEditorSearch, apply: applyEditorSearch } =
  useTableSearch(() => {
    editorTerm.value = editorSearch.value.trim().slice(0, 120);
  });
const {
  data: editorPage,
  error: editorError,
  loading: loadingEditors,
  reload: reloadEditors,
} = useCatalogLoad(
  computed<MemberQuery | undefined>(() =>
    canManage.value && activeTab.value === 'roles'
      ? { page: 1, page_size: 20, q: editorTerm.value, role: 'editor' }
      : undefined,
  ),
  listMembers,
);
const noEditors = computed(
  () =>
    !editorTerm.value && !loadingEditors.value && editorPage.value?.total === 0,
);
const editorOptions = computed(() => {
  const items = editorPage.value?.items ?? [];
  const selected = selectedEditor.value;
  const records =
    selected && !items.some((item) => item.id === selected.id)
      ? [selected, ...items]
      : items;
  return records.map(({ display_name, id, username }) => ({
    label:
      display_name === username ? username : `${display_name} · ${username}`,
    value: id,
  }));
});
const filtered = computed(() =>
  Boolean(query.value.q || query.value.role || query.value.status),
);
const roles = computed(() => [
  { label: $t('members.role.super_admin'), value: 'super_admin' },
  { label: $t('members.role.admin'), value: 'admin' },
  { label: $t('members.role.editor'), value: 'editor' },
]);
const statuses = computed(() => [
  { label: $t('members.status.invited'), value: 'invited' },
  { label: $t('members.status.active'), value: 'active' },
  { label: $t('members.status.disabled'), value: 'disabled' },
]);
const { rowSelection } = usePageRowSelection(() => data.value?.items);
const columns = computed<TableColumnsType<TeamMember>>(() => [
  { dataIndex: 'username', title: $t('members.username'), width: 180 },
  { dataIndex: 'display_name', title: $t('members.displayName'), width: 165 },
  { key: 'role', title: $t('members.role.label'), width: 140 },
  { key: 'status', title: $t('members.status.label'), width: 115 },
  { key: 'created_at', title: $t('members.createdAt'), width: 175 },
  { key: 'actions', title: $t('catalog.operations'), width: 340 },
]);
const permissions = [
  { key: 'readCatalog', editor: 'allowed' },
  { key: 'maintainDrafts', editor: 'assignable' },
  { key: 'changePassword', editor: 'allowed' },
  { key: 'manageFiles', editor: 'assignable' },
  { key: 'publishBatches', editor: 'restricted' },
  { key: 'manageBrands', editor: 'restricted' },
  { key: 'manageMembers', editor: 'restricted' },
  { key: 'manageAdmins', editor: 'restricted' },
  { key: 'registrationRole', editor: 'restricted' },
] as const;
const permissionColumns = computed<
  TableColumnsType<(typeof permissions)[number]>
>(() => [
  { key: 'permission', title: $t('members.permission.label'), width: 330 },
  { key: 'super_admin', title: $t('members.role.super_admin'), width: 175 },
  { key: 'admin', title: $t('members.role.admin'), width: 135 },
  { key: 'editor', title: $t('members.role.editor'), width: 135 },
]);

function applyFilters() {
  const q = filters.search.trim();
  const { role, status } = filters;
  const current = query.value;
  if (
    q === (current.q ?? '') &&
    role === current.role &&
    status === current.status &&
    current.page === 1
  )
    return;
  query.value = {
    page: 1,
    page_size: current.page_size,
    ...(q && { q }),
    ...(role && { role }),
    ...(status && { status }),
  };
}

function resetFilters() {
  filters.search = '';
  filters.role = undefined;
  filters.status = undefined;
  apply();
}

function paginate(page: number, size: number) {
  query.value = { ...query.value, page, page_size: size };
}

function searchEditors(term: string) {
  editorSearch.value = term;
  scheduleEditorSearch();
}

function selectEditor(id: unknown) {
  if (selectedEditor.value?.id !== id) {
    selectedEditor.value = editorPage.value?.items.find(
      (item) => item.id === id,
    );
  }
}

function refreshMembers() {
  selectedEditor.value = undefined;
  reload();
  reloadEditors();
}

function memberCreated(member: TeamMember) {
  refreshMembers();
  if (activeTab.value === 'roles' && member.role === 'editor') {
    editorSearch.value = '';
    applyEditorSearch();
    selectedEditor.value = member;
  }
}

function assignPermissions() {
  if (selectedEditor.value) authorization.value?.open(selectedEditor.value);
}
</script>

<template>
  <StaffPage>
    <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-2xl font-semibold">
          {{ $t('page.team.membersAndRoles') }}
        </h1>
        <p class="mt-1 text-sm text-muted-foreground">
          {{ $t('members.description') }}
        </p>
      </div>
      <div
        v-if="canManage && activeTab === 'members'"
        class="flex flex-wrap gap-2"
      >
        <InviteStaff v-if="memberInvitationsEnabled" />
        <Button type="primary" @click="editor?.open()">
          <template #icon><Plus aria-hidden="true" class="size-4" /></template>
          {{ $t('members.create') }}
        </Button>
      </div>
    </div>

    <Alert
      v-if="!canManage"
      :message="$t('members.forbidden')"
      show-icon
      type="warning"
    />
    <Tabs v-else v-model:active-key="activeTab">
      <TabPane key="members" :tab="$t('members.membersTab')">
        <section
          class="overflow-hidden rounded-lg border border-border bg-card"
        >
          <form
            class="flex flex-wrap items-center gap-2 p-3"
            @submit.prevent="apply"
          >
            <Input
              v-model:value="filters.search"
              :aria-label="$t('members.search')"
              :placeholder="$t('members.search')"
              class="max-w-full flex-[1_1_16rem]"
              :maxlength="120"
              allow-clear
              @update:value="() => schedule()"
            >
              <template #prefix
                ><Search
                  aria-hidden="true"
                  class="size-4 text-muted-foreground"
              /></template>
            </Input>
            <Select
              v-model:value="filters.role"
              :aria-label="$t('members.role.label')"
              :options="roles"
              :placeholder="$t('members.allRoles')"
              class="w-36"
              allow-clear
              @update:value="apply"
            />
            <Select
              v-model:value="filters.status"
              :aria-label="$t('members.status.label')"
              :options="statuses"
              :placeholder="$t('members.allStatuses')"
              class="w-36"
              allow-clear
              @update:value="apply"
            />
            <Button html-type="submit">
              <template #icon
                ><Search aria-hidden="true" class="size-4"
              /></template>
              {{ $t('catalog.filter') }}
            </Button>
            <Button @click="resetFilters">
              <template #icon
                ><Eraser aria-hidden="true" class="size-4"
              /></template>
              {{ $t('catalog.clear') }}
            </Button>
          </form>
          <Alert
            v-if="error"
            :message="error"
            class="mx-3 mb-3"
            show-icon
            type="error"
          >
            <template #action>
              <Button size="small" @click="reload">
                <template #icon
                  ><RotateCw aria-hidden="true" class="size-4"
                /></template>
                {{ $t('catalog.reload') }}
              </Button>
            </template>
          </Alert>
          <Skeleton v-if="loading && !data" class="p-4" active />
          <Table
            v-else-if="data"
            :columns="columns"
            :row-selection="rowSelection"
            :data-source="data.items"
            :loading="{ spinning: loading, delay: 200 }"
            :pagination="false"
            :scroll="{ x: 1130 }"
            row-key="id"
          >
            <template #emptyText>
              <Empty
                :description="
                  $t(filtered ? 'catalog.noMatch' : 'catalog.noItems')
                "
                :image="Empty.PRESENTED_IMAGE_SIMPLE"
              />
            </template>
            <template #bodyCell="{ column, record }">
              <div
                v-if="column.dataIndex === 'username' && record.pending_email"
              >
                {{ record.username }}
                <div class="break-all text-xs text-muted-foreground">
                  {{ record.pending_email }}
                </div>
              </div>
              <Tag
                v-else-if="column.key === 'role'"
                :color="record.role === 'super_admin' ? 'gold' : record.role === 'admin' ? 'blue' : undefined"
                class="m-0"
              >
                <span class="inline-flex items-center gap-1 align-middle">
                  <Crown v-if="record.role === 'super_admin'" aria-hidden="true" class="size-3.5" />
                  {{ $t(`members.role.${record.role}`) }}
                </span>
              </Tag>
              <Tag
                v-else-if="column.key === 'status'"
                :color="record.status === 'active' ? 'success' : undefined"
                class="m-0"
              >
                {{ $t(`members.status.${record.status}`) }}
              </Tag>
              <span v-else-if="column.key === 'created_at'">{{
                displayTime(record.created_at)
              }}</span>
              <span
                v-else-if="column.key === 'actions' && !canManageMember(record as TeamMember)"
                class="text-sm text-muted-foreground"
              >{{ $t('members.readOnly') }}</span>
              <div
                v-else-if="column.key === 'actions'"
                class="flex flex-wrap items-center justify-center gap-x-1"
              >
                <Button
                  size="small"
                  type="link"
                  @click="account?.open(record as TeamMember, 'access')"
                >
                  <template #icon
                    ><SquarePen aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('members.account.edit') }}
                </Button>
                <Button
                  v-if="record.role === 'editor'"
                  size="small"
                  type="link"
                  @click="authorization?.open(record as TeamMember)"
                >
                  <template #icon
                    ><Settings aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('members.authorization.title') }}
                </Button>
                <Button
                  size="small"
                  type="link"
                  @click="account?.open(record as TeamMember, 'password')"
                >
                  <template #icon
                    ><LockKeyhole aria-hidden="true" class="size-4"
                  /></template>
                  {{ $t('members.account.resetPassword') }}
                </Button>
              </div>
            </template>
          </Table>
          <CatalogPagination
            v-if="data"
            :current="data.page"
            :page-size="data.page_size"
            :total="data.total"
            @change="paginate"
          />
        </section>
      </TabPane>

      <TabPane key="roles" :tab="$t('members.rolesTab')">
        <section
          class="overflow-hidden rounded-lg border border-border bg-card"
        >
          <div class="space-y-3 border-b border-border px-4 py-4">
            <h2 class="text-base font-semibold">
              {{ $t('members.assignment.title') }}
            </h2>
            <Alert
              v-if="editorError"
              :message="editorError"
              show-icon
              type="error"
            >
              <template #action>
                <Button size="small" @click="reloadEditors">
                  {{ $t('catalog.reload') }}
                </Button>
              </template>
            </Alert>
            <div
              v-else-if="noEditors"
              class="flex flex-wrap items-center gap-3"
            >
              <span class="text-sm text-muted-foreground">{{
                $t('members.assignment.empty')
              }}</span>
              <Button type="primary" @click="editor?.open()">
                <template #icon
                  ><Plus aria-hidden="true" class="size-4"
                /></template>
                {{ $t('members.assignment.addEditor') }}
              </Button>
            </div>
            <div v-else class="flex flex-wrap items-center gap-2">
              <Select
                :aria-label="$t('members.assignment.selectEditor')"
                :filter-option="false"
                :loading="loadingEditors"
                :options="editorOptions"
                :placeholder="$t('members.assignment.selectEditor')"
                :value="selectedEditor?.id"
                class="w-64 max-w-full"
                allow-clear
                show-search
                @change="selectEditor"
                @search="searchEditors"
              />
              <Button
                type="primary"
                :disabled="!selectedEditor"
                @click="assignPermissions"
              >
                <template #icon
                  ><Settings aria-hidden="true" class="size-4"
                /></template>
                {{ $t('members.authorization.title') }}
              </Button>
            </div>
          </div>
          <p class="px-4 py-3 text-sm text-muted-foreground">
            {{ $t('members.roleHelp') }}
          </p>
          <Table
            :columns="permissionColumns"
            :data-source="[...permissions]"
            :pagination="false"
            :scroll="{ x: 775 }"
            row-key="key"
          >
            <template #bodyCell="{ column, record }">
              <span v-if="column.key === 'permission'">{{
                $t(`members.permission.${record.key}`)
              }}</span>
              <span
                v-else
                class="inline-flex items-center justify-center gap-1.5"
              >
                <template
                  v-if="column.key === 'super_admin' ||
                    (column.key === 'admin' && !['manageAdmins', 'registrationRole'].includes(record.key)) ||
                    record.editor === 'allowed'"
                >
                  <Check aria-hidden="true" class="size-4 text-success" />
                  {{ $t('members.allowed') }}
                </template>
                <span v-else class="text-muted-foreground">{{
                  $t(`members.${record.editor}`)
                }}</span>
              </span>
            </template>
          </Table>
        </section>
      </TabPane>
    </Tabs>
    <CreateMemberDialog
      v-if="canManage"
      ref="editor"
      @created="memberCreated"
    />
    <MemberAccountDialog
      v-if="canManage"
      ref="account"
      @changed="refreshMembers"
    />
    <MemberPermissionsDialog v-if="canManage" ref="authorization" />
  </StaffPage>
</template>
