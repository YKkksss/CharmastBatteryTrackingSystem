<script lang="ts" setup>
import type { AssignableRole, TeamMember } from '#/api/core/members';

import { reactive, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Plus } from '@vben/icons';

import {
  Alert,
  Form,
  FormItem,
  Input,
  InputPassword,
  Select,
  message,
} from 'ant-design-vue';

import { createMember } from '#/api/core/members';
import { getApiMessage } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import { useMemberAccess } from './use-member-access';

const emit = defineEmits<{ created: [member: TeamMember] }>();
const form = reactive({
  password: '',
  role: 'editor' as AssignableRole,
  username: '',
});
const error = ref('');
const saving = ref(false);
const { canAssign, roleOptions } = useMemberAccess();
const dismiss = useDialogDismiss({
  close: () => dialogApi.close(),
  isBusy: () => saving.value,
  isDirty: () =>
    Boolean(form.username || form.password || form.role !== 'editor'),
});
const [Dialog, dialogApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onCancel: dismiss,
  onClickOutside: dismiss,
  onClosed: reset,
  onConfirm: submit,
});

function reset() {
  form.username = '';
  form.password = '';
  form.role = 'editor';
  error.value = '';
}

function open() {
  reset();
  dialogApi.open();
}

async function submit() {
  if (saving.value || !canAssign(form.role)) return;
  const username = form.username.trim().toLowerCase();
  if (!/^[a-z0-9][a-z0-9._-]{2,63}$/.test(username)) {
    error.value = $t('members.usernameHint');
    return;
  }
  const passwordLength = Array.from(form.password).length;
  if (passwordLength < 12 || passwordLength > 30 || !form.password.trim()) {
    error.value = $t('members.passwordLength');
    return;
  }

  error.value = '';
  saving.value = true;
  let member: TeamMember;
  try {
    member = await createMember({
      password: form.password,
      role: form.role,
      username,
    });
  } catch (reason) {
    error.value = getApiMessage(reason, $t('members.createFailed'));
    return;
  } finally {
    saving.value = false;
  }
  form.password = '';
  await dialogApi.close();
  message.success($t('members.created', { username: member.username }));
  emit('created', member);
}

defineExpose({ open });
</script>

<template>
  <Dialog
    centered
    class="w-[min(480px,calc(100vw_-_20px))]"
    content-class="min-h-0 px-5"
    :confirm-text="$t('members.create')"
    :fullscreen-button="false"
    :submitting="saving"
    :title="$t('members.create')"
  >
    <Alert v-if="error" :message="error" class="mb-4" show-icon type="error" />
    <Form :disabled="saving" layout="vertical" @submit.prevent="submit">
      <FormItem
        :label="$t('members.username')"
        html-for="new-member-username"
        required
      >
        <Input
          id="new-member-username"
          v-model:value="form.username"
          :maxlength="64"
          autocomplete="off"
          aria-required="true"
        />
      </FormItem>
      <FormItem
        :extra="$t('members.passwordHint')"
        :label="$t('members.initialPassword')"
        html-for="new-member-password"
        required
      >
        <InputPassword
          id="new-member-password"
          v-model:value="form.password"
          autocomplete="new-password"
          aria-required="true"
          @press-enter.prevent="submit"
        />
      </FormItem>
      <FormItem
        :label="$t('members.role.label')"
        html-for="new-member-role"
        class="!mb-0"
      >
        <Select
          id="new-member-role"
          v-model:value="form.role"
          :disabled="roleOptions.length < 2"
          :options="roleOptions"
        />
      </FormItem>
    </Form>
    <template #confirmIcon>
      <Plus aria-hidden="true" class="size-4" />
    </template>
  </Dialog>
</template>
