<script lang="ts" setup>
import type {
  AssignablePermission,
  MemberPermissions,
  TeamMember,
} from '#/api/core/members';

import { computed, onBeforeUnmount, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Check, RotateCw } from '@vben/icons';

import { Alert, Button, Checkbox, Skeleton, message } from 'ant-design-vue';

import {
  getMemberDialogError,
  readMemberPermissions,
  updateMemberPermissions,
} from '#/api/core/members';
import { getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

const member = shallowRef<TeamMember>();
const original = shallowRef<MemberPermissions>();
const selected = shallowRef(new Set<string>());
const error = ref('');
const loading = ref(false);
const saving = ref(false);
const stale = ref(false);
let controller: AbortController | undefined;

const dirty = computed(() => {
  const current = original.value?.permissions;
  return Boolean(
    current &&
    (selected.value.size !== current.length ||
      current.some((permission) => !selected.value.has(permission))),
  );
});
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
  () => dirty.value && !stale.value && !loading.value && !saving.value,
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

function reset() {
  controller?.abort();
  controller = undefined;
  member.value = undefined;
  original.value = undefined;
  selected.value = new Set();
  error.value = '';
  stale.value = false;
  loading.value = false;
}

function apply(result: MemberPermissions) {
  original.value = result;
  selected.value = new Set(result.permissions);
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
      if (result.role !== 'editor') {
        original.value = undefined;
        error.value = $t('members.authorization.administratorsHelp');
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
  if (target.role !== 'editor') return;
  reset();
  member.value = target;
  modal.open();
  void load();
}

function toggle(items: AssignablePermission[], checked: boolean) {
  const next = new Set(selected.value);
  for (const { code } of items) {
    if (checked) next.add(code);
    else next.delete(code);
  }
  selected.value = next;
}

async function save() {
  if (!member.value || !original.value || !canSave.value) return;
  error.value = '';
  saving.value = true;
  try {
    apply(
      await updateMemberPermissions(member.value.id, {
        permissions: [...selected.value].sort(),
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
        <span class="font-semibold">{{ member?.display_name }}</span>
        <span
          v-if="member?.username !== member?.display_name"
          class="text-muted-foreground"
        >
          {{ member?.username }}
        </span>
      </div>
      <div class="grid gap-3 rounded-md bg-muted/60 p-4 text-sm sm:grid-cols-2">
        <div>
          <p class="mb-1 font-medium">
            {{ $t('members.authorization.allMembers') }}
          </p>
          <p class="m-0 text-muted-foreground">
            {{ $t('members.authorization.allMembersHelp') }}
          </p>
        </div>
        <div>
          <p class="mb-1 font-medium">
            {{ $t('members.authorization.administrators') }}
          </p>
          <p class="m-0 text-muted-foreground">
            {{ $t('members.authorization.administratorsHelp') }}
          </p>
        </div>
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
      <fieldset
        v-for="[group, items] in groups"
        v-else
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
            :aria-label="item.label"
            :checked="selected.has(item.code)"
            :disabled="saving || stale"
            @update:checked="toggle([item], Boolean($event))"
          >
            {{ item.label }}
          </Checkbox>
        </div>
      </fieldset>
    </div>
    <template #confirmIcon
      ><Check aria-hidden="true" class="size-4"
    /></template>
  </Dialog>
</template>
