<script lang="ts" setup>
import type { TeamMember } from '#/api/core/members';

import { computed, onBeforeUnmount, ref, shallowRef, useId, watch } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { ChevronRight, Inbox } from '@vben/icons';

import { Alert, Button, Form, FormItem, Input, InputPassword, message, Segmented } from 'ant-design-vue';

import { getPersonalProfile } from '#/api/core/auth';
import {
  confirmAdminTransfer,
  getMemberDialogError,
  readMemberPermissions,
  requestAdminTransfer,
} from '#/api/core/members';
import { getApiErrorCode, getHttpStatus } from '#/api/request';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';
import { sealPassword } from '#/views/_core/authentication/seal-password';

import { useMemberAccess } from './use-member-access';

const emit = defineEmits<{ changed: [] }>();
const auth = useAuthStore();
const { canTransferTo } = useMemberAccess();
const formId = useId();
const member = shallowRef<TeamMember>();
const version = ref<number>();
const maskedEmail = ref<string>();
const method = ref<'email' | 'password'>('password');
const password = ref('');
const challenge = ref('');
const code = ref('');
const remaining = ref(0);
const error = ref('');
const sending = ref(false);
const saving = ref(false);
const busy = computed(() => saving.value || sending.value);
const ready = computed(() => !!member.value && canTransferTo(member.value) && !!version.value && !busy.value);
const byEmail = computed(() => method.value === 'email');
const options = computed(() => [
  { label: $t('members.transfer.password'), value: 'password' },
  { label: $t('members.transfer.email'), value: 'email', disabled: !maskedEmail.value },
]);
const canSubmit = computed(() => ready.value && (byEmail.value
  ? !!challenge.value && /^\d{6}$/.test(code.value)
  : !!password.value));
let controller: AbortController | undefined;
let timer: ReturnType<typeof setInterval>;

function reset() {
  controller?.abort();
  member.value = undefined;
  version.value = undefined;
  maskedEmail.value = undefined;
  method.value = 'password';
  password.value = code.value = challenge.value = error.value = '';
}

const [Dialog, modal] = useVbenModal({
  onBeforeClose: () => !busy.value,
  onClosed: reset,
  onConfirm: submit,
});
onBeforeUnmount(() => {
  controller?.abort();
  clearInterval(timer);
});
watch(method, () => {
  password.value = code.value = error.value = '';
});

function failed(reason: unknown) {
  error.value = getMemberDialogError(reason, $t('members.transfer.failed'));
  if (getHttpStatus(reason) === 404 || getApiErrorCode(reason) === 'VERSION_MISMATCH') {
    version.value = undefined;
    emit('changed');
  }
}

async function open(target: TeamMember) {
  if (!canTransferTo(target) || busy.value) return;
  reset();
  member.value = target;
  const abort = new AbortController();
  controller = abort;
  modal.open();
  try {
    const current = await readMemberPermissions(target.id, abort.signal);
    if (abort.signal.aborted) return;
    if (!canTransferTo({ ...current, id: target.id })) {
      error.value = $t('members.transfer.changed');
      emit('changed');
      return;
    }
    version.value = current.version;
    const { email } = await getPersonalProfile(abort.signal);
    if (abort.signal.aborted) return;
    maskedEmail.value = email ? `${email[0]}***${email.slice(email.lastIndexOf('@'))}` : '';
  } catch (reason) {
    if (!abort.signal.aborted) failed(reason);
  }
}

async function send() {
  if (!ready.value || !byEmail.value || !maskedEmail.value || remaining.value || !member.value || !version.value) return;
  sending.value = true;
  error.value = code.value = '';
  try {
    const result = await requestAdminTransfer(member.value.id, version.value, 'email');
    challenge.value = result.challenge;
    remaining.value = result.resend_after ?? 60;
    const deadline = Date.now() + remaining.value * 1000;
    clearInterval(timer);
    timer = setInterval(() => {
      remaining.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      if (!remaining.value) clearInterval(timer);
    }, 1000);
  } catch (reason) {
    failed(reason);
  } finally {
    sending.value = false;
  }
}

async function submit() {
  const recipient = member.value;
  const expected = version.value;
  if (!canSubmit.value || !recipient || !expected) return;
  if ([...password.value].length > 1024) {
    error.value = $t('account-security.currentPasswordTooLong');
    return;
  }
  saving.value = true;
  error.value = '';
  try {
    if (byEmail.value) {
      await confirmAdminTransfer(recipient.id, {
        method: 'email', version: expected, code: code.value, challenge: challenge.value,
      });
    } else {
      const issued = await requestAdminTransfer(recipient.id, expected, 'password');
      const sealed = await sealPassword(password.value, {
        question: issued.challenge, public_key: issued.public_key,
      });
      await confirmAdminTransfer(recipient.id, {
        method: 'password', version: expected, challenge: issued.challenge, encrypted_password: sealed,
      });
    }
  } catch (reason) {
    failed(reason);
    return;
  } finally {
    saving.value = false;
    password.value = code.value = '';
  }
  await modal.close();
  message.success($t('members.transfer.success'));
  await auth.clearLocalSession();
}

defineExpose({ open });
</script>

<template>
  <Dialog
    centered
    class="w-[min(520px,calc(100vw_-_20px))]"
    content-class="px-4 py-5 sm:px-6"
    :confirm-disabled="!canSubmit"
    :confirm-text="$t('members.transfer.confirm')"
    :fullscreen-button="false"
    :submitting="saving"
    :title="$t('members.transfer.title')"
  >
    <div class="flex flex-col gap-5">
      <div class="grid grid-cols-[1fr_auto_1fr] items-center gap-3 rounded-lg border border-border bg-muted/40 p-4">
        <div class="min-w-0">
          <div class="text-sm text-muted-foreground">{{ $t('members.transfer.owner') }}</div>
          <div class="mt-1 break-all font-semibold">{{ auth.session?.user.username }}</div>
        </div>
        <ChevronRight aria-hidden="true" class="size-5 text-muted-foreground" />
        <div class="min-w-0">
          <div class="text-sm text-muted-foreground">{{ $t('members.transfer.recipient') }}</div>
          <div class="mt-1 break-all font-semibold text-primary">{{ member?.username }}</div>
        </div>
      </div>
      <div>
        <p class="mb-3">{{ $t('members.transfer.verify') }}</p>
        <Segmented v-model:value="method" block :disabled="!ready" :options="options" size="large" />
        <p v-if="maskedEmail === ''" class="mt-2 text-sm text-muted-foreground">
          {{ $t('members.transfer.unbound') }}
        </p>
      </div>
      <Form :disabled="!ready" layout="vertical" @submit.prevent>
        <FormItem v-if="byEmail" :html-for="`${formId}-code`" :label="$t('account-security.code')" class="!mb-0" required>
          <div class="flex gap-2">
            <Input
              :id="`${formId}-code`" v-model:value="code"
              autocomplete="one-time-code" class="min-w-0" inputmode="numeric"
              :maxlength="6" :placeholder="$t('signin.codeHint')" size="large"
            />
            <Button
              class="shrink-0" type="primary" ghost size="large" :loading="sending"
              :disabled="!ready || !!remaining" @click="send"
            >
              <template #icon><Inbox aria-hidden="true" class="size-4" /></template>
              {{ remaining ? $t('account-security.wait', { seconds: remaining }) : $t('account-security.send') }}
            </Button>
          </div>
          <p class="mt-2 break-all text-sm text-muted-foreground" role="status">
            {{ $t(challenge ? 'members.transfer.sent' : 'members.transfer.address', { email: maskedEmail }) }}
          </p>
        </FormItem>
        <FormItem v-else :html-for="`${formId}-password`" :label="$t('account-security.currentPassword')" class="!mb-0" required>
          <InputPassword
            :id="`${formId}-password`" v-model:value="password"
            autocomplete="current-password" :maxlength="2048" size="large"
          />
        </FormItem>
      </Form>
      <Alert v-if="error" :message="error" role="alert" show-icon type="error" />
      <Alert :message="$t('members.transfer.warning')" show-icon type="warning" />
    </div>
  </Dialog>
</template>
