<script lang="ts" setup>
import type { TableColumnsType } from 'ant-design-vue';

import type {
  AssignableRole,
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
  Segmented,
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
import TransferAdminDialog from './transfer-admin-dialog.vue';
import { useMemberAccess } from './use-member-access';

const { administrator, allowsPage, superAdministrator } = useStaffPermissions();
const canManage = computed(() => administrator.value && allowsPage('page.members'));
const { canManageMember, canAssign, canTransferTo, roleOptions } = useMemberAccess();
const activeTab = ref('members');
const editor = useTemplateRef('editor');
const authorization = useTemplateRef('authorization');
const account = useTemplateRef('account');
const transfer = useTemplateRef('transfer');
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
const targetRole = ref<AssignableRole>('editor');
const memberSearch = ref('');
const memberTerm = ref('');
const selectedMember = shallowRef<TeamMember>();
const { schedule: scheduleMemberSearch, apply: applyMemberSearch } =
  useTableSearch(() => {
    memberTerm.value = memberSearch.value.trim().slice(0, 120);
  });
const {
  data: targetPage,
  error: targetError,
  loading: loadingTargets,
  reload: reloadTargets,
} = useCatalogLoad(
  computed<MemberQuery | undefined>(() =>
    canManage.value && activeTab.value === 'roles' && canAssign(targetRole.value)
      ? { page: 1, page_size: 20, q: memberTerm.value, role: targetRole.value }
      : undefined,
  ),
  listMembers,
);
const targetMembers = computed(() =>
  (targetPage.value?.items ?? []).filter(
    (item) => item.role === targetRole.value && canManageMember(item),
  ),
);
const memberOptions = computed(() => {
  const items = targetMembers.value;
  const selected = selectedMember.value;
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
  { dataIndex: 'username', title: $t('members.username'), width: 135 },
  { dataIndex: 'display_name', title: $t('members.displayName'), width: 125 },
  { key: 'role', title: $t('members.role.label'), width: 110 },
  { key: 'status', title: $t('members.status.label'), width: 90 },
  { key: 'created_at', title: $t('members.createdAt'), width: 175 },
  { key: 'actions', title: $t('catalog.operations'), width: superAdministrator.value ? 460 : 340 },
]);
const permissions = [
  { key: 'readCatalog', admin: 'assignable', editor: 'assignable' },
  { key: 'maintainDrafts', admin: 'assignable', editor: 'assignable' },
  { key: 'changePassword', admin: 'allowed', editor: 'allowed' },
  { key: 'manageFiles', admin: 'assignable', editor: 'assignable' },
  { key: 'publishBatches', admin: 'assignable', editor: 'restricted' },
  { key: 'manageBrands', admin: 'assignable', editor: 'restricted' },
  { key: 'manageMembers', admin: 'assignable', editor: 'restricted' },
  { key: 'manageAdmins', admin: 'restricted', editor: 'restricted' },
  { key: 'registrationRole', admin: 'restricted', editor: 'restricted' },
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

function changeRole(value: unknown) {
  if ((value !== 'admin' && value !== 'editor') || !canAssign(value)) return;
  selectedMember.value = undefined;
  targetRole.value = value;
  memberSearch.value = '';
  applyMemberSearch();
}

function searchMembers(term: string) {
  memberSearch.value = term;
  scheduleMemberSearch();
}

function selectMember(id: unknown) {
  if (selectedMember.value?.id !== id) {
    selectedMember.value = targetMembers.value.find((item) => item.id === id);
  }
  memberSearch.value = '';
  applyMemberSearch();
}

function refreshMembers() {
  selectedMember.value = undefined;
  reload();
  reloadTargets();
}

function memberCreated(member: TeamMember) {
  refreshMembers();
  if (activeTab.value === 'roles' && canManageMember(member)) {
    changeRole(member.role);
    selectedMember.value = member;
  }
}

function assignPermissions() {
  if (selectedMember.value) authorization.value?.open(selectedMember.value);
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
            :scroll="{ x: superAdministrator ? 1140 : 1050 }"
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
                class="flex flex-wrap items-center justify-center gap-1"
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
                <Button
                  v-if="canTransferTo(record as TeamMember)"
                  size="small"
                  type="link"
                  class="!text-orange-700 hover:!text-orange-600 dark:!text-orange-400"
                  @click="transfer?.open(record as TeamMember)"
                >
                  <template #icon><Crown aria-hidden="true" class="size-4" /></template>
                  {{ $t('members.transfer.title') }}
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
              v-if="targetError"
              :message="targetError"
              show-icon
              type="error"
            >
              <template #action>
                <Button size="small" @click="reloadTargets">
                  {{ $t('catalog.reload') }}
                </Button>
              </template>
            </Alert>
            <div class="flex flex-wrap items-center gap-3">
              <Segmented
                v-if="roleOptions.length > 1"
                :aria-label="$t('members.role.label')"
                :options="roleOptions"
                :value="targetRole"
                @change="changeRole"
              />
              <Select
                :key="targetRole"
                :aria-label="$t('members.assignment.select', { role: $t('members.role.' + targetRole) })"
                :filter-option="false"
                :loading="loadingTargets"
                :options="memberOptions"
                :placeholder="$t('members.assignment.select', { role: $t('members.role.' + targetRole) })"
                :value="selectedMember?.id"
                class="w-72 max-w-full"
                allow-clear
                show-search
                @change="selectMember"
                @search="searchMembers"
              />
              <Button
                type="primary"
                :disabled="!selectedMember || !canManageMember(selectedMember)"
                @click="assignPermissions"
              >
                <template #icon
                  ><Settings aria-hidden="true" class="size-4"
                /></template>
                {{ $t('members.authorization.title') }}
              </Button>
              <Button
                v-if="!memberTerm && !loadingTargets && targetPage?.total === 0"
                @click="editor?.open()"
              >
                <template #icon><Plus aria-hidden="true" class="size-4" /></template>
                {{ $t('members.create') }}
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
                v-else-if="column.key === 'super_admin' || column.key === 'admin' || column.key === 'editor'"
                class="inline-flex items-center justify-center gap-1.5"
              >
                <template
                  v-if="column.key === 'super_admin' || record[column.key] === 'allowed'"
                >
                  <Check aria-hidden="true" class="size-4 text-success" />
                  {{ $t('members.allowed') }}
                </template>
                <span v-else class="text-muted-foreground">{{
                  $t(`members.${record[column.key]}`)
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
    <TransferAdminDialog
      v-if="superAdministrator"
      ref="transfer"
      @changed="refreshMembers"
    />
  </StaffPage>
</template>
