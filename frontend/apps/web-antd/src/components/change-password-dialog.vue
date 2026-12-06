<script setup lang="ts">
import { computed, reactive, ref, useId } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Save } from '@vben/icons';

import { Alert, Form, FormItem, InputPassword, message } from 'ant-design-vue';

import { changePasswordApi } from '#/api/core/auth';
import { getApiErrorCode, getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';

const authStore = useAuthStore();
const formId = useId();
const saving = ref(false);
const error = ref('');
const fields = reactive({ confirmation: '', current: '', next: '' });
const allFilled = computed(() =>
  Boolean(fields.current && fields.next && fields.confirmation),
);

const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onCancel: () => dismiss(),
  onClickOutside: () => dismiss(),
  onClosed: reset,
  onConfirm: submit,
});
const dismiss = useDialogDismiss({
  close: () => modalApi.close(),
  isBusy: () => saving.value,
  isDirty: () => Boolean(fields.current || fields.next || fields.confirmation),
});

function reset() {
  fields.current = '';
  fields.next = '';
  fields.confirmation = '';
  error.value = '';
}

function open() {
  reset();
  modalApi.open();
}

async function submit() {
  if (saving.value || !allFilled.value) return;
  error.value = '';
  if ([...fields.current].length > 1024) {
    error.value = $t('account-security.currentPasswordTooLong');
    return;
  }
  const size = [...fields.next].length;
  if (size < 12 || size > 1024 || !fields.next.trim()) {
    error.value = $t('account-security.passwordRule');
    return;
  }
  if (fields.next === fields.current) {
    error.value = $t('account-security.passwordMustDiffer');
    return;
  }
  if (fields.next !== fields.confirmation) {
    error.value = $t('authentication.confirmPasswordTip');
    return;
  }

  saving.value = true;
  try {
    await changePasswordApi(fields.current, fields.next);
  } catch (reason) {
    if (getHttpStatus(reason) === 401) {
      await authStore.expireSession();
      return;
    }
    error.value =
      getApiErrorCode(reason) === 'CURRENT_PASSWORD_INVALID'
        ? $t('account-security.currentPasswordInvalid')
        : getApiMessage(reason, $t('account-security.changeFailed'));
    return;
  } finally {
    saving.value = false;
  }

  reset();
  await modalApi.close();
  message.success($t('account-security.changed'));
  await authStore.clearLocalSession();
}

defineExpose({ open });
</script>

<template>
  <Modal
    :confirm-disabled="!allFilled"
    :confirm-text="$t('account-security.savePassword')"
    :fullscreen-button="false"
    :submitting="saving"
    :title="$t('account-security.changePassword')"
    centered
    class="w-[min(440px,calc(100vw_-_20px))]"
    content-class="space-y-3 px-4 py-4 sm:px-6"
    open-auto-focus
  >
    <p class="text-sm text-muted-foreground">
      {{ $t('account-security.sessionNotice') }}
    </p>
    <Alert v-if="error" :message="error" role="alert" show-icon type="error" />
    <Form :disabled="saving" class="space-y-3" layout="vertical">
      <FormItem
        :html-for="`${formId}-current`"
        :label="$t('account-security.currentPassword')"
        class="!mb-0"
        required
      >
        <InputPassword
          :id="`${formId}-current`"
          v-model:value="fields.current"
          :maxlength="2048"
          aria-required="true"
          autocomplete="current-password"
        />
      </FormItem>
      <FormItem
        :extra="$t('account-security.passwordRule')"
        :html-for="`${formId}-next`"
        :label="$t('account-security.newPassword')"
        class="!mb-0"
        required
      >
        <InputPassword
          :id="`${formId}-next`"
          v-model:value="fields.next"
          :maxlength="2048"
          aria-required="true"
          autocomplete="new-password"
        />
      </FormItem>
      <FormItem
        :html-for="`${formId}-confirmation`"
        :label="$t('authentication.confirmPassword')"
        class="!mb-0"
        required
      >
        <InputPassword
          :id="`${formId}-confirmation`"
          v-model:value="fields.confirmation"
          :maxlength="2048"
          aria-required="true"
          autocomplete="new-password"
          @press-enter="submit"
        />
      </FormItem>
    </Form>
    <template #confirmIcon><Save aria-hidden="true" class="size-4" /></template>
  </Modal>
</template>
