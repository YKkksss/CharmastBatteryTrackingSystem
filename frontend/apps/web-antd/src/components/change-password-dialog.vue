<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, useId, watch } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Inbox, Save } from '@vben/icons';

import { Alert, Button, Form, FormItem, Input, InputPassword, message, Segmented } from 'ant-design-vue';

import { platform } from '#/api/core/platform';
import { sealPassword } from '#/views/_core/authentication/seal-password';
import { changePasswordApi, getPersonalProfile, resetPersonalPassword, sendPersonalResetEmail } from '#/api/core/auth';
import { getApiErrorCode, getApiMessage, getHttpStatus } from '#/api/request';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';

const authStore = useAuthStore();
const formId = useId();
const saving = ref(false);
const error = ref('');
const fields = reactive({ confirmation: '', current: '', next: '' });
const mode = ref<'email' | 'password'>('password');
const byEmail = computed(() => mode.value === 'email');
const bound = ref<null | string>();
const email = ref('');
const code = ref('');
const sending = ref(false);
const busy = computed(() => saving.value || sending.value);
const challenge = ref<Awaited<ReturnType<typeof sendPersonalResetEmail>>>();
const remaining = ref(0);
const options = computed(() => [
  { label: $t('account-security.byPassword'), value: 'password' },
  { label: $t('account-security.byEmail'), value: 'email', disabled: !bound.value },
]);
const matches = computed(() => !!bound.value && email.value.trim().toLowerCase() === bound.value.trim().toLowerCase());
const minimum = computed(() => Math.max(12, platform.value.password_length));
const rule = computed(() => byEmail.value
  ? $t('signin.policy', { minimum: minimum.value })
  : $t('account-security.passwordRule'));
let timer: ReturnType<typeof setInterval>;
let controller: AbortController | undefined;

watch(mode, () => {
  fields.current = fields.next = fields.confirmation = '';
  code.value = error.value = '';
});
watch(email, () => {
  error.value = code.value = '';
});
onUnmounted(() => {
  controller?.abort();
  clearInterval(timer);
});

const allFilled = computed(() =>
  Boolean(!busy.value && fields.next && fields.confirmation &&
    (byEmail.value ? matches.value && challenge.value && /^\d{6}$/.test(code.value) : fields.current)),
);

const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !busy.value,
  onCancel: () => dismiss(),
  onClickOutside: () => dismiss(),
  onClosed: reset,
  onConfirm: submit,
});
const dismiss = useDialogDismiss({
  close: () => modalApi.close(),
  isBusy: () => busy.value,
  isDirty: () => Boolean(code.value || fields.current || fields.next || fields.confirmation),
});

function reset() {
  controller?.abort();
  clearInterval(timer);
  mode.value = 'password';
  bound.value = undefined;
  email.value = code.value = '';
  challenge.value = undefined;
  remaining.value = 0;
  fields.current = '';
  fields.next = '';
  fields.confirmation = '';
  error.value = '';
}

async function open(address?: string | null) {
  reset();
  bound.value = address;
  modalApi.open();
  if (address !== undefined) return;
  const abort = new AbortController();
  controller = abort;
  try {
    const profile = await getPersonalProfile(abort.signal);
    if (!abort.signal.aborted) bound.value = profile.email;
  } catch (reason) {
    if (!abort.signal.aborted) error.value = getApiMessage(reason, $t('account-security.emailFailed'));
  }
}

async function send() {
  if (busy.value || remaining.value) return;
  if (!matches.value) {
    error.value = $t('account-security.emailMismatch');
    return;
  }
  sending.value = true;
  error.value = code.value = '';
  try {
    const result = await sendPersonalResetEmail(email.value.trim());
    challenge.value = result;
    remaining.value = result.resend_after;
    const deadline = Date.now() + result.resend_after * 1000;
    clearInterval(timer);
    timer = setInterval(() => {
      remaining.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      if (Date.now() >= Date.parse(result.expires_at)) {
        clearInterval(timer);
        challenge.value = undefined;
        if (byEmail.value) error.value = $t('account-security.expired');
      }
    }, 1000);
  } catch (reason) {
    error.value = getApiMessage(reason, $t('account-security.emailFailed'));
  } finally {
    sending.value = false;
  }
}

async function submit() {
  if (saving.value || !allFilled.value) return;
  error.value = '';
  if ([...fields.current].length > 1024) {
    error.value = $t('account-security.currentPasswordTooLong');
    return;
  }
  const size = [...fields.next].length;
  if (size < minimum.value || size > 30 || !fields.next.trim() ||
      (byEmail.value && !(/[a-z]/.test(fields.next) && /[A-Z]/.test(fields.next) && /[0-9]/.test(fields.next)))) {
    error.value = rule.value;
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
    if (byEmail.value) {
      const pending = challenge.value;
      if (!pending) return;
      const sealed = await sealPassword(fields.next, {
        question: pending.challenge,
        public_key: pending.public_key,
      });
      await resetPersonalPassword({
        email: email.value.trim(),
        challenge: pending.challenge,
        code: code.value,
        encrypted_password: sealed,
      });
    } else {
      await changePasswordApi(fields.current, fields.next);
    }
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
    :confirm-text="$t(byEmail ? 'signin.reset' : 'account-security.savePassword')"
    :fullscreen-button="false"
    :submitting="saving"
    :title="$t('account-security.changePassword')"
    centered
    class="w-[min(480px,calc(100vw_-_20px))]"
    content-class="px-4 py-5 sm:px-6"
    open-auto-focus
  >
    <Segmented v-model:value="mode" block :options="options" :disabled="busy" size="large" />
    <p v-if="bound === null || bound === ''" class="mt-3 text-sm text-muted-foreground">
      {{ $t('account-security.needsEmail') }}
    </p>
    <p class="mb-4 mt-3 text-sm text-muted-foreground">
      {{ $t('account-security.sessionNotice') }}
    </p>
    <Alert v-if="error" :message="error" role="alert" show-icon type="error" />
    <Form :disabled="busy" class="password-form mt-4" layout="vertical">
      <template v-if="byEmail">
        <FormItem :html-for="`${formId}-email`" :label="$t('account-security.email')" class="!mb-0" required>
          <Input :id="`${formId}-email`" v-model:value="email" type="email" autocomplete="email"
            :maxlength="254" :placeholder="$t('signin.emailHint')" @press-enter.prevent="send" />
        </FormItem>
        <FormItem :html-for="`${formId}-code`" :label="$t('account-security.code')" class="!mb-0" required>
          <div class="flex gap-2">
            <Input :id="`${formId}-code`" v-model:value="code" class="min-w-0" inputmode="numeric"
              :maxlength="6" autocomplete="one-time-code" :placeholder="$t('signin.codeHint')" />
            <Button type="primary" ghost class="shrink-0" :loading="sending"
              :disabled="busy || !!remaining || !email.trim()" @click="send">
              <template #icon><Inbox class="size-4" /></template>
              {{ remaining ? $t('account-security.wait', { seconds: remaining }) : $t('account-security.send') }}
            </Button>
          </div>
          <p v-if="challenge && matches" role="status" class="mt-2 break-all text-xs text-muted-foreground">
            {{ $t('account-security.sent', { email: email.trim() }) }}
          </p>
        </FormItem>
      </template>
      <FormItem
        v-else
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
        :extra="rule"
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

<style scoped>
.password-form {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
}
.password-form :deep(input::-ms-reveal) {
  display: none;
}
</style>
