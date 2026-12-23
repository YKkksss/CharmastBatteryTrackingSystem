<script lang="ts" setup>
import type {
  AssignablePage,
  AssignablePermission,
  MemberPermissions,
  TeamMember,
} from '#/api/core/members';

import { computed, onBeforeUnmount, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Check, RotateCw } from '@vben/icons';

import {
  Alert,
  Button,
  Checkbox,
  message,
  Skeleton,
  Tag,
  TabPane,
  Tabs,
} from 'ant-design-vue';

import {
  getMemberDialogError,
  readMemberPermissions,
  updateMemberPermissions,
} from '#/api/core/members';
import { getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useMemberAccess } from './use-member-access';

const { canManageMember } = useMemberAccess();
const member = shallowRef<TeamMember>();
const original = shallowRef<MemberPermissions>();
const selectedOperations = shallowRef(new Set<string>());
const selectedPages = shallowRef(new Set<string>());
const activeTab = ref('pages');
const error = ref('');
const loading = ref(false);
const saving = ref(false);
const stale = ref(false);
let controller: AbortController | undefined;

const dirty = computed(() =>
  original.value
    ? selectionChanged(original.value.permissions, selectedOperations.value)
      || selectionChanged(original.value.pages, selectedPages.value)
    : false,
);
const pageTitleKeys: Record<string, string> = {
  'page.analytics': 'analytics.title',
  'page.audit': 'audit.title',
  'page.batches': 'catalog.batches',
  'page.brands': 'page.brand.workspaceTitle',
  'page.files': 'files.menu',
  'page.links': 'qr.title',
  'page.members': 'page.team.membersAndRoles',
  'page.models': 'catalog.modelsMenu',
  'page.sites': 'sites.title',
  'page.tutorial': 'tutorial.title',
  'page.reviews': 'reviews.title',
  'page.workspace': 'page.dashboard.workspace',
};
const pages = computed(() =>
  (original.value?.available_pages ?? []).map((page) => {
    const title = pageTitleKeys[page.code];
    return { ...page, label: title ? $t(title) : page.label };
  }),
);
const groups = computed(() => {
  const result = new Map<string, AssignablePermission[]>();
  for (const item of original.value?.available ?? []) {
    const existing = result.get(item.group) ?? [];
    existing.push(item);
    result.set(item.group, existing);
  }
  return [...result];
});
const canSave = computed(
  () => !!member.value && canManageMember(member.value) && dirty.value && !stale.value && !loading.value && !saving.value,
);
const currentItems = computed<AssignablePage[]>(() =>
  activeTab.value === 'pages' ? pages.value : original.value?.available ?? [],
);
const currentSelection = computed(() =>
  activeTab.value === 'pages' ? selectedPages.value : selectedOperations.value,
);
const hasLocked = computed(() => currentItems.value.some((item) => !item.assignable));
const canSelect = (checked: boolean) =>
  !saving.value && !stale.value && currentItems.value.some(
    (item) => item.assignable && currentSelection.value.has(item.code) !== checked,
  );
const dismiss = useDialogDismiss({
  close: () => modal.close(),
  isBusy: () => saving.value,
  isDirty: () => dirty.value,
});
const [Dialog, modal] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onCancel: dismiss,
  onClickOutside: dismiss,
  onClosed: reset,
  onConfirm: save,
});

onBeforeUnmount(() => controller?.abort());

function selectionChanged(current: string[], selection: Set<string>) {
  return (
    selection.size !== current.length ||
    current.some((code) => !selection.has(code))
  );
}

function reset() {
  controller?.abort();
  controller = undefined;
  member.value = undefined;
  original.value = undefined;
  selectedOperations.value = new Set();
  selectedPages.value = new Set();
  activeTab.value = 'pages';
  error.value = '';
  stale.value = false;
  loading.value = false;
}

function apply(result: MemberPermissions) {
  original.value = result;
  selectedOperations.value = new Set(result.permissions);
  selectedPages.value = new Set(result.pages);
}

async function load() {
  const target = member.value;
  if (!target) return;
  controller?.abort();
  const current = new AbortController();
  controller = current;
  error.value = '';
  loading.value = true;
  try {
    const result = await readMemberPermissions(target.id, current.signal);
    if (controller === current) {
      if (result.role !== target.role || !canManageMember(target)) {
        original.value = undefined;
        error.value = $t('members.account.accessChanged');
        return;
      }
      if (
        !Array.isArray(result.pages) ||
        !Array.isArray(result.available_pages)
      ) {
        original.value = undefined;
        error.value = $t('members.authorization.pagesUnavailable');
        return;
      }
      apply(result);
      stale.value = false;
    }
  } catch (reason) {
    if (!current.signal.aborted) {
      error.value = getMemberDialogError(
        reason,
        $t('members.authorization.loadFailed'),
      );
    }
  } finally {
    if (controller === current) loading.value = false;
  }
}

function open(target: TeamMember) {
  if (!canManageMember(target)) return;
  reset();
  member.value = target;
  modal.open();
  void load();
}

function toggle(checked: boolean, code?: string) {
  if (saving.value || stale.value) return;
  const next = new Set(currentSelection.value);
  for (const item of currentItems.value) {
    if (!item.assignable || (code && code !== item.code)) continue;
    if (checked) next.add(item.code);
    else next.delete(item.code);
  }
  if (activeTab.value === 'pages') selectedPages.value = next;
  else selectedOperations.value = next;
}

async function save() {
  if (!member.value || !original.value || !canSave.value) return;
  error.value = '';
  saving.value = true;
  try {
    apply(
      await updateMemberPermissions(member.value.id, {
        pages: [...selectedPages.value].sort(),
        permissions: [...selectedOperations.value].sort(),
        version: original.value.version,
      }),
    );
  } catch (reason) {
    stale.value = [404, 409, 412].includes(getHttpStatus(reason) ?? 0);
    error.value = getMemberDialogError(
      reason,
      $t('members.authorization.saveFailed'),
    );
    return;
  } finally {
    saving.value = false;
  }
  await modal.close();
  message.success($t('members.authorization.saved'));
}

defineExpose({ open });
</script>

<template>
  <Dialog
    centered
    class="w-[min(700px,calc(100vw_-_20px))]"
    content-class="min-h-0 px-5"
    :confirm-disabled="!canSave"
    :confirm-text="$t('members.authorization.save')"
    :fullscreen-button="false"
    :submitting="saving"
    :title="$t('members.authorization.title')"
  >
    <div class="space-y-4">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <Tag v-if="member" :color="member.role === 'admin' ? 'blue' : 'green'">
          {{ $t(`members.role.${member.role}`) }}
        </Tag>
        <span class="font-semibold">{{ member?.display_name }}</span>
        <span
          v-if="member?.username !== member?.display_name"
          class="text-muted-foreground"
        >
          {{ member?.username }}
        </span>
      </div>
      <Alert v-if="error" :message="error" show-icon type="error">
        <template v-if="stale || !original" #action>
          <Button :loading="loading" size="small" @click="load">
            <template #icon
              ><RotateCw aria-hidden="true" class="size-4"
            /></template>
            {{ $t('catalog.reload') }}
          </Button>
        </template>
      </Alert>
      <Skeleton v-if="loading" active :paragraph="{ rows: 5 }" />
      <template v-else-if="original">
        <Tabs v-model:active-key="activeTab">
          <TabPane key="pages" :tab="$t('members.authorization.pages')" />
          <TabPane key="operations" :tab="$t('members.authorization.operations')" />
        </Tabs>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-sm text-muted-foreground" aria-live="polite">
            {{ $t('members.authorization.selected', { count: currentSelection.size, total: currentItems.length }) }}
          </span>
          <div class="flex gap-2">
            <Button type="link" size="small" :disabled="!canSelect(true)" @click="toggle(true)">
              {{ $t('members.authorization.selectAll') }}
            </Button>
            <Button type="link" size="small" :disabled="!canSelect(false)" @click="toggle(false)">
              {{ $t('members.authorization.clear') }}
            </Button>
          </div>
        </div>
        <p v-if="hasLocked" class="text-sm text-muted-foreground">{{ $t('members.authorization.locked') }}</p>
        <div v-if="activeTab === 'pages'" class="grid gap-x-4 gap-y-3 rounded-md border border-border p-4 sm:grid-cols-2">
          <Checkbox
            v-for="item in pages"
            :key="item.code"
            class="!mx-0"
            :aria-label="item.label"
            :checked="selectedPages.has(item.code)"
            :disabled="saving || stale || !item.assignable"
            @update:checked="toggle(Boolean($event), item.code)"
          >
            {{ item.label }}
          </Checkbox>
        </div>
        <div v-else class="space-y-3">
          <fieldset
            v-for="[group, items] in groups"
            :key="group"
            class="m-0 min-w-0 rounded-md border border-border p-3"
          >
            <legend class="mb-0 w-auto px-1.5 text-sm font-medium">
              {{ group }}
            </legend>
            <div class="grid gap-x-4 gap-y-2 sm:grid-cols-2">
              <Checkbox
                v-for="item in items"
                :key="item.code"
                class="!mx-0"
                :aria-label="item.label"
                :checked="selectedOperations.has(item.code)"
                :disabled="saving || stale || !item.assignable"
                @update:checked="toggle(Boolean($event), item.code)"
              >
                {{ item.label }}
              </Checkbox>
            </div>
          </fieldset>
        </div>
        <p class="text-sm text-muted-foreground">{{ $t('members.authorization.pagesHelp') }}</p>
      </template>
    </div>
    <template #confirmIcon
      ><Check aria-hidden="true" class="size-4"
    /></template>
  </Dialog>
</template>
