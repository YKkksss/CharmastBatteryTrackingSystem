<script setup lang="ts">
import type { LoginQuestion } from '#/api/core/auth';
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { Inbox, LockKeyhole, RotateCw } from '@vben/icons';
import {
  Alert,
  Button,
  Input,
  InputPassword,
  Modal,
  Segmented,
} from 'ant-design-vue';
import { getLoginQuestion, resetPassword, sendLoginEmail, sendResetEmail } from '#/api/core/auth';
import {
  platform,
  loadPlatform,
  memberInvitationsEnabled,
  register,
  registerCode,
} from '#/api/core/platform';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';
import { sealPassword } from './seal-password';
import StaffRegister from './staff-register.vue';

defineOptions({ name: 'Login' });
const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const invitation = computed(() =>
  memberInvitationsEnabled
    ? new URLSearchParams(route.hash.slice(1)).get('invite') || undefined
    : undefined,
);
const signup = ref(false);
const recovering = ref(false);
const resetDone = ref(false);
const registering = computed(
  () => !!invitation.value || (signup.value && platform.value.registration),
);
const settingPassword = computed(() => registering.value || recovering.value);
const registrationFields = ref<InstanceType<typeof StaffRegister>>();
const registrationKey = ref('');
function back() {
  recovering.value = false;
  signup.value = false;
  if (invitation.value) void router.replace({ name: 'Login' });
}

const mode = ref<'email' | 'password'>('email');
const options = computed(() => [
  { label: $t('signin.emailMode'), value: 'email' },
  { label: $t('signin.passwordMode'), value: 'password' },
]);
const email = ref('');
const account = ref('');
const password = ref('');
const code = ref('');
const sending = ref(false);
const sealing = ref(false);
const error = ref('');
const verifying = ref(false);
const puzzle = ref<LoginQuestion>();
const loading = ref(false);
const answer = ref('');
const challengeError = ref('');
const key = 'pbdmps.login.pending';
const now = ref(Date.now());
const until = ref(0);
const token = ref('');
const sentTo = ref('');
const expiry = ref(0);
const remaining = computed(() =>
  Math.max(0, Math.ceil((until.value - now.value) / 1000)),
);
const pending = computed(
  () =>
    sentTo.value === email.value.trim().toLowerCase() &&
    !!token.value &&
    expiry.value > now.value,
);
const busy = computed(
  () => auth.loginLoading || sealing.value || sending.value,
);
const validEmail = computed(() =>
  /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value.trim()),
);
const solved = computed(() => {
  const q = puzzle.value;
  return (
    q &&
    /^\d{1,3}$/.test(answer.value) &&
    Number(answer.value) ===
      (q.operator === '+' ? q.left + q.right : q.left * q.right)
  );
});
const ready = computed(() =>
  mode.value === 'password'
    ? account.value.trim() && password.value && solved.value
    : pending.value &&
      /^\d{6}$/.test(code.value) &&
      (!settingPassword.value ||
        (registrationFields.value?.valid && !!registrationKey.value)),
);
let timer: number;
let sequence = 0;
function clearPending() {
  token.value = '';
  try {
    sessionStorage.removeItem(key);
  } catch {}
}
function restorePending() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
    if (
      saved?.expiry > Date.now() &&
      typeof saved.email === 'string' &&
      typeof saved.token === 'string'
    ) {
      email.value = sentTo.value = saved.email;
      token.value = saved.token;
      until.value = saved.until;
      expiry.value = saved.expiry;
    } else clearPending();
  } catch {}
}
onMounted(() => {
  void loadPlatform();
  if (!registering.value) restorePending();
  timer = window.setInterval(() => {
    now.value = Date.now();
    if (token.value && now.value >= expiry.value) clearPending();
  }, 500);
});
onUnmounted(() => {
  window.clearInterval(timer);
  sequence++;
});
watch([registering, invitation, recovering], () => {
  sequence++;
  resetDone.value = false;
  const previousEmail = mode.value === 'password' ? account.value : email.value;
  mode.value = 'email';
  email.value = recovering.value && previousEmail.includes('@') ? previousEmail.trim() : '';
  code.value = '';
  password.value = '';
  error.value = '';
  auth.sessionError = '';
  registrationKey.value = '';
  token.value = '';
  until.value = 0;
  verifying.value = false;
  loading.value = false;
  if (!settingPassword.value) restorePending();
});
watch(email, () => {
  code.value = '';
  error.value = '';
  auth.sessionError = '';
});
watch(mode, () => {
  sequence++;
  loading.value = false;
  error.value = '';
  auth.sessionError = '';
  password.value = '';
  code.value = '';
  puzzle.value = undefined;
  if (mode.value === 'password') {
    if (!account.value) account.value = email.value.trim();
    void refresh();
  }
});
async function refresh() {
  const id = ++sequence;
  answer.value = '';
  puzzle.value = undefined;
  loading.value = true;
  challengeError.value = '';
  try {
    const q = await getLoginQuestion(
      recovering.value ? 'reset' : registering.value ? 'register' : mode.value,
    );
    if (id === sequence) puzzle.value = q;
  } catch (e) {
    if (id === sequence)
      challengeError.value = getApiMessage(e, $t('signin.unavailable'));
  } finally {
    if (id === sequence) loading.value = false;
  }
}
function openVerification() {
  if (remaining.value || busy.value || verifying.value) return;
  error.value = '';
  auth.sessionError = '';
  if (!validEmail.value) {
    error.value = $t('signin.invalidEmail');
    return;
  }
  verifying.value = true;
  void refresh();
}
async function send() {
  if (!solved.value || !puzzle.value || busy.value || remaining.value) return;
  sending.value = true;
  const target = email.value.trim().toLowerCase();
  try {
    const result = registering.value
      ? await registerCode(
          target,
          puzzle.value.question,
          Number(answer.value),
          invitation.value,
        )
      : await (recovering.value ? sendResetEmail : sendLoginEmail)(
          target,
          puzzle.value.question,
          Number(answer.value),
        );
    now.value = Date.now();
    sentTo.value = target;
    token.value = result.challenge;
    registrationKey.value =
      'public_key' in result && typeof result.public_key === 'string'
        ? result.public_key
        : '';
    expiry.value = Date.parse(result.expires_at);
    until.value = now.value + result.resend_after * 1000;
    code.value = '';
    verifying.value = false;
    if (settingPassword.value) return;
    try {
      sessionStorage.setItem(
        key,
        JSON.stringify({
          email: target,
          token: token.value,
          expiry: expiry.value,
          until: until.value,
        }),
      );
    } catch {}
  } catch (e) {
    const reason =
      getHttpStatus(e) === 404
        ? $t('signin.mailOff')
        : getApiMessage(e, $t('signin.unavailable'));
    await refresh();
    challengeError.value = reason;
  } finally {
    sending.value = false;
  }
}
async function submit() {
  if (!ready.value || busy.value) return;
  resetDone.value = false;
  error.value = '';
  auth.sessionError = '';
  if (settingPassword.value) {
    if (!registrationFields.value) return;
    sealing.value = true;
    try {
      const credentials = await registrationFields.value.credentials(
        token.value,
        registrationKey.value,
      );
      if (recovering.value) {
        const target = email.value.trim();
        try {
          await resetPassword({
            email: target,
            encrypted_password: credentials.encrypted_password,
            challenge: token.value,
            code: code.value,
          });
        } catch (e) {
          error.value = getApiMessage(e, $t('signin.resetFailed'));
          return;
        }
        clearPending();
        back();
        await nextTick();
        account.value = target;
        mode.value = 'password';
        resetDone.value = true;
        return;
      }
      await auth.authenticate(() =>
        register({
          ...credentials,
          email: email.value.trim(),
          challenge: token.value,
          code: code.value,
        }),
      );
      if (auth.session) clearPending();
    } catch {
      error.value = $t('signin.secureError');
    } finally {
      sealing.value = false;
    }
    return;
  }
  if (mode.value === 'email') {
    await auth.authLogin({
      email: email.value.trim(),
      challenge: token.value,
      code: code.value,
    });
    if (auth.session) clearPending();
    return;
  }
  const q = puzzle.value;
  if (!q) return;
  sealing.value = true;
  try {
    const sealed = await sealPassword(password.value, q);
    await auth.authLogin({
      username: account.value.trim(),
      encrypted_password: sealed,
      question: q.question,
      answer: Number(answer.value),
    });
    if (!auth.session) await refresh();
    else clearPending();
  } catch {
    error.value = $t('signin.secureError');
  } finally {
    sealing.value = false;
  }
}
</script>
<template>
  <section class="login-panel" :class="{ registration: settingPassword }">
    <h1 class="text-[28px] font-semibold leading-tight">
      {{
        $t(
          recovering
            ? 'signin.recover'
            : invitation
            ? 'signin.invited'
            : registering
              ? 'signin.join'
              : 'page.auth.login',
        )
      }}
    </h1>
    <Segmented
      v-if="!settingPassword"
      v-model:value="mode"
      :options="options"
      block
      size="large"
      :disabled="busy"
      class="login-modes"
    />
    <Alert v-if="resetDone" show-icon type="success" :message="$t('signin.resetDone')" />
    <Alert
      v-if="auth.sessionError || error"
      :message="auth.sessionError || error"
      show-icon
      type="error"
    />
    <form @submit.prevent="submit" novalidate>
      <StaffRegister
        v-if="registering"
        :key="invitation"
        ref="registrationFields"
        :busy="busy"
      />
      <template v-if="mode === 'email'">
        <div>
          <label for="login-email">{{ $t('signin.email') }}</label>
          <Input
            id="login-email"
            v-model:value="email"
            type="email"
            autocomplete="email"
            size="large"
            :maxlength="254"
            :disabled="busy"
            :placeholder="
              $t(
                invitation
                  ? 'signin.inviteEmail'
                  : registering
                    ? 'signin.registerEmail'
                    : 'signin.emailHint',
              )
            "
          >
            <template #prefix
              ><Inbox class="size-4 text-muted-foreground" /></template
          ></Input>
        </div>
        <div>
          <label for="login-code">{{ $t('signin.code') }}</label>
          <div class="code-row">
            <Input
              id="login-code"
              v-model:value="code"
              size="large"
              inputmode="numeric"
              autocomplete="one-time-code"
              :maxlength="6"
              :disabled="busy"
              :placeholder="$t('signin.codeHint')"
            />
            <Button
              size="large"
              class="send"
              :disabled="remaining > 0 || busy"
              @click="openVerification"
            >
              <template #icon><Inbox class="size-4" /></template>
              {{
                remaining
                  ? $t('signin.wait', { seconds: remaining })
                  : $t('signin.send')
              }}
            </Button>
          </div>
          <p
            v-if="pending"
            role="status"
            class="mt-2 text-xs text-muted-foreground"
          >
            {{ $t(recovering ? 'signin.resetSent' : registering ? 'signin.registerSent' : 'signin.sent') }}
          </p>
        </div>
        <StaffRegister v-if="recovering" ref="registrationFields" :busy="busy" reset />
      </template>
      <template v-else>
        <div>
          <label for="login-account">{{ $t('signin.account') }}</label>
          <Input
            id="login-account"
            v-model:value="account"
            autocomplete="username"
            :disabled="busy"
            size="large"
            :maxlength="254"
            :placeholder="$t('signin.accountHint')"
          />
        </div>
        <div>
          <label for="login-password">{{ $t('signin.password') }}</label>
          <InputPassword
            id="login-password"
            v-model:value="password"
            autocomplete="current-password"
            :maxlength="1024"
            :disabled="busy"
            size="large"
            :placeholder="$t('signin.passwordHint')"
          >
            <template #prefix
              ><LockKeyhole class="size-4 text-muted-foreground" /></template
          ></InputPassword>
        </div>
      </template>
      <component
        :is="mode === 'email' ? Modal : 'div'"
        v-if="mode === 'password' || verifying"
        v-bind="
          mode === 'email'
            ? {
                open: verifying,
                centered: true,
                width: 410,
                title: $t('signin.human'),
                closable: !sending,
                maskClosable: false,
                keyboard: !sending,
                confirmLoading: sending,
                okText: $t('signin.continue'),
                cancelText: $t('files.cancel'),
                okButtonProps: { disabled: !solved },
              }
            : {}
        "
        @ok="send"
        @cancel="verifying = false"
      >
        <label for="login-answer" :class="{ 'mt-5': verifying }">{{
          verifying ? $t('signin.compute') : $t('signin.human')
        }}</label>
        <div class="question-row">
          <span class="equation">{{
            puzzle
              ? [puzzle.left, puzzle.operator, puzzle.right, '='].join(' ')
              : '…'
          }}</span>
          <Input
            id="login-answer"
            v-model:value="answer"
            inputmode="numeric"
            autocomplete="off"
            size="large"
            :maxlength="3"
            :disabled="!puzzle || busy"
            :placeholder="$t('signin.answer')"
            @press-enter.prevent="verifying ? send() : submit()"
          />
          <Button
            size="large"
            :aria-label="$t('signin.refresh')"
            :title="$t('signin.refresh')"
            :loading="loading"
            :disabled="busy"
            @click="refresh"
            ><template #icon><RotateCw class="size-4" /></template
          ></Button>
        </div>
        <p
          v-if="challengeError || (answer && !solved)"
          role="alert"
          class="mt-2 text-sm text-red-600"
        >
          {{ challengeError || $t('signin.incorrect') }}
        </p>
      </component>
      <Button
        block
        html-type="submit"
        type="primary"
        size="large"
        :loading="auth.loginLoading || sealing"
        :disabled="!ready || sending"
        class="submit-login"
        >{{ $t(recovering ? 'signin.reset' : registering ? 'signin.register' : 'signin.submit') }}</Button
      >
    </form>
    <Button v-if="settingPassword" block type="link" :disabled="busy" @click="back">
      {{ $t('signin.back') }}
    </Button>
    <div v-else class="flex flex-wrap items-center justify-between">
      <Button v-if="platform.registration" type="link" :disabled="busy" @click="signup = true">
        {{ $t('signin.join') }}
      </Button>
      <Button class="ms-auto" type="link" :disabled="busy" @click="recovering = true">
        {{ $t('signin.forgot') }}
      </Button>
    </div>
  </section>
</template>
<style scoped>
.login-panel,
form {
  display: grid;
  gap: 22px;
  min-width: 0;
  grid-template-columns: minmax(0, 1fr);
}
.login-panel {
  width: 100%;
  max-width: 420px;
  margin: auto;
}
.login-modes {
  padding: 4px;
  border-radius: 8px;
}
.login-modes :deep(.ant-segmented-item-label) {
  font-size: 14px;
  line-height: 38px;
  padding-inline: 4px;
}
.login-modes :deep(.ant-segmented-item-selected) {
  color: hsl(var(--primary));
  font-weight: 600;
}
.registration,
.registration form {
  gap: 14px;
}
.registration {
  padding-block: 12px;
}
.registration form :deep(label),
label {
  display: block;
  font-weight: 500;
  margin-bottom: 8px;
  font-size: 14px;
}
.code-row,
.question-row {
  display: grid;
  align-items: center;
  gap: 10px;
  grid-template-columns: minmax(0, 1fr) auto;
}
.question-row {
  grid-template-columns: auto minmax(0, 1fr) 44px;
}
.equation {
  background: hsl(var(--muted));
  border-radius: 6px;
  padding-inline: 16px;
  line-height: 44px;
  font-size: 17px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.login-panel :deep(.ant-input-affix-wrapper),
.login-panel :deep(.ant-input-lg:not(.ant-input-affix-wrapper input)),
.question-row :deep(.ant-input),
.ant-btn-lg {
  height: 44px;
  font-size: 15px;
}
.login-panel :deep(.ant-input-prefix) {
  margin-inline-end: 10px;
}
.send {
  font-size: 14px;
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 128px;
}
.send:not(:disabled) {
  color: hsl(var(--primary));
  border-color: hsl(var(--primary) / 0.32);
  background: hsl(var(--primary) / 0.06);
}
.send:not(:disabled):hover {
  background: hsl(var(--primary) / 0.12);
  border-color: hsl(var(--primary));
}
.submit-login {
  font-weight: 600;
  margin-top: 4px;
}
</style>
