<script lang="ts" setup>
import type { MemberRole, TeamMember } from '#/api/core/members';

import { computed, onBeforeUnmount, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import {
  Alert,
  Button,
  Form,
  FormItem,
  InputPassword,
  Select,
  message,
} from 'ant-design-vue';

import {
  getMemberDialogError,
  readMemberPermissions,
  resetMemberPassword,
  updateMemberAccess,
} from '#/api/core/members';
import { getApiErrorCode, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useMemberAccess } from './use-member-access';

const emit = defineEmits<{ changed: [] }>();
const { canAssign, canManageMember, roleOptions } = useMemberAccess();
const member = shallowRef<TeamMember>();
const mode = ref<'access' | 'password'>('access');
const role = ref<MemberRole>('editor');
const status = ref<'active' | 'disabled'>('disabled');
const password = ref('');
const version = ref<number>();
const original = shallowRef<Pick<TeamMember, 'role' | 'status'>>();
const error = ref('');
const loading = ref(false);
const saving = ref(false);
let controller: AbortController | undefined;
const dirty = computed(() =>
  mode.value === 'password'
    ? Boolean(password.value)
    : Boolean(
        original.value &&
        (role.value !== original.value.role ||
          status.value !== original.value.status),
      ),
);
const canSave = computed(
  () =>
    dirty.value &&
    !!member.value &&
    canManageMember(member.value) &&
    canAssign(role.value) &&
    !loading.value &&
    !saving.value &&
    (mode.value === 'password' || !!version.value),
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
  onClosed() {
    controller?.abort();
    controller = undefined;
    member.value = undefined;
    password.value = '';
  },
  onConfirm: save,
});
onBeforeUnmount(() => controller?.abort());
const statuses = computed(() => [
  { value: 'active', label: $t('members.status.active') },
  { value: 'disabled', label: $t('members.status.disabled') },
]);

async function load() {
  const target = member.value;
  if (!target || mode.value !== 'access') return;
  controller?.abort();
  const current = new AbortController();
  controller = current;
  error.value = '';
  loading.value = true;
  try {
    const result = await readMemberPermissions(target.id, current.signal);
    if (controller !== current) return;
    if (!canAssign(result.role)) {
      version.value = undefined;
      error.value = $t('members.account.accessChanged');
      emit('changed');
      return;
    }
    role.value = result.role;
    status.value = result.status === 'active' ? 'active' : 'disabled';
    original.value = result;
    version.value = result.version;
  } catch (reason) {
    if (!current.signal.aborted) {
      error.value = getMemberDialogError(
        reason,
        $t('members.account.loadFailed'),
      );
    }
  } finally {
    if (controller === current) loading.value = false;
  }
}

function open(target: TeamMember, action: 'access' | 'password') {
  if (!canManageMember(target)) return;
  controller?.abort();
  controller = undefined;
  member.value = target;
  mode.value = action;
  role.value = target.role;
  status.value = target.status === 'active' ? 'active' : 'disabled';
  password.value = '';
  version.value = undefined;
  original.value = undefined;
  error.value = '';
  loading.value = false;
  modal.open();
  if (action === 'access') void load();
}

async function save() {
  const target = member.value;
  if (!target || !canSave.value || !canAssign(role.value)) return;
  const updatingPassword = mode.value === 'password';
  const length = Array.from(password.value).length;
  if (
    updatingPassword &&
    (length < 12 || length > 30 || !password.value.trim())
  ) {
    error.value = $t('members.passwordLength');
    return;
  }
  saving.value = true;
  error.value = '';
  try {
    if (updatingPassword) await resetMemberPassword(target.id, password.value);
    else if (version.value)
      await updateMemberAccess(target.id, {
        role: role.value,
        status: status.value,
        version: version.value,
      });
  } catch (reason) {
    error.value = getMemberDialogError(
      reason,
      $t('members.account.saveFailed'),
    );
    if (
      !updatingPassword &&
      (getHttpStatus(reason) === 404 ||
        getApiErrorCode(reason) === 'VERSION_MISMATCH')
    ) {
      version.value = undefined;
      emit('changed');
    }
    return;
  } finally {
    saving.value = false;
  }
  password.value = '';
  await modal.close();
  message.success(
    $t(
      updatingPassword
        ? 'members.account.passwordSaved'
        : 'members.account.saved',
    ),
  );
  emit('changed');
}

defineExpose({ open });
</script>

<template>
  <Dialog
    centered
    class="w-[min(480px,calc(100vw_-_20px))]"
    content-class="min-h-0 px-5"
    :confirm-disabled="!canSave"
    :confirm-text="$t('members.account.save')"
    :fullscreen-button="false"
    :submitting="saving"
    :title="
      $t(
        mode === 'access'
          ? 'members.account.edit'
          : 'members.account.resetPassword',
      )
    "
  >
    <p class="mb-3 text-sm text-muted-foreground">
      {{ member?.username }} · {{ $t('members.account.sessionNotice') }}
    </p>
    <Alert v-if="error" :message="error" class="mb-4" show-icon type="error">
      <template v-if="mode === 'access' && version === undefined" #action>
        <Button :loading="loading" size="small" @click="load">
          {{ $t('catalog.reload') }}
        </Button>
      </template>
    </Alert>
    <Form
      :disabled="
        loading || saving || (mode === 'access' && version === undefined)
      "
      layout="vertical"
      @submit.prevent="save"
    >
      <template v-if="mode === 'access'">
        <FormItem
          :label="$t('members.role.label')"
          html-for="update-member-role"
        >
          <Select
            id="update-member-role"
            v-model:value="role"
            :disabled="roleOptions.length < 2 || loading || saving || !version"
            :options="roleOptions"
          />
        </FormItem>
        <FormItem
          :label="$t('members.status.label')"
          html-for="update-member-status"
          class="!mb-0"
        >
          <Select
            id="update-member-status"
            v-model:value="status"
            :options="statuses"
          />
        </FormItem>
      </template>
      <FormItem
        v-else
        :label="$t('members.account.newPassword')"
        :extra="$t('members.passwordHint')"
        html-for="reset-member-password"
        class="!mb-0"
        required
      >
        <InputPassword
          id="reset-member-password"
          v-model:value="password"
          autocomplete="new-password"
          aria-required="true"
          @press-enter.prevent="save"
        />
      </FormItem>
    </Form>
  </Dialog>
</template>
