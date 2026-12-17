<script setup lang="ts">
import { computed, ref } from 'vue';
import { LockKeyhole, UserRoundPen } from '@vben/icons';
import { Input, InputPassword } from 'ant-design-vue';
import { platform } from '#/api/core/platform';
import { $t } from '#/locales';
import { sealPassword } from './seal-password';

const props = defineProps<{ busy: boolean; reset?: boolean }>();
const username = ref('');
const password = ref('');
const confirmation = ref('');
const minimum = computed(() => Math.max(12, platform.value.password_length));
const nameOK = computed(() =>
  /^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$/.test(username.value.trim()),
);
const passwordOK = computed(() => {
  const text = password.value;
  const length = [...text].length;
  return (
    length >= minimum.value &&
    length <= 30 &&
    /[A-Z]/.test(text) &&
    /[a-z]/.test(text) &&
    /[0-9]/.test(text)
  );
});
const mismatch = computed(
  () => !!confirmation.value && confirmation.value !== password.value,
);
const valid = computed(
  () =>
    (props.reset || nameOK.value) && passwordOK.value && password.value === confirmation.value,
);
async function credentials(challenge: string, publicKey: string) {
  if (!valid.value) throw new Error('invalid');
  return {
    username: username.value.trim(),
    encrypted_password: await sealPassword(password.value, {
      question: challenge,
      public_key: publicKey,
    }),
  };
}
defineExpose({ valid, credentials });
</script>

<template>
  <div v-if="!reset">
    <label for="register-username">{{ $t('signin.username') }}</label>
    <Input
      id="register-username"
      v-model:value="username"
      :disabled="busy"
      autocomplete="username"
      :maxlength="64"
      size="large"
      :placeholder="$t('signin.usernameHint')"
    >
      <template #prefix
        ><UserRoundPen class="size-4 text-muted-foreground"
      /></template>
    </Input>
    <p
      v-if="username && !nameOK"
      class="mt-1 text-xs text-red-600"
      role="alert"
    >
      {{ $t('page.auth.usernameFormat') }}
    </p>
  </div>
  <div>
    <label for="register-password">{{ $t(reset ? 'signin.newPassword' : 'signin.password') }}</label>
    <InputPassword
      id="register-password"
      v-model:value="password"
      :disabled="busy"
      autocomplete="new-password"
      size="large"
      aria-describedby="registration-policy"
      :placeholder="$t('signin.passwordHint')"
    >
      <template #prefix
        ><LockKeyhole class="size-4 text-muted-foreground"
      /></template>
    </InputPassword>
    <p
      id="registration-policy"
      class="mt-1.5 text-xs leading-5"
      :class="
        !password
          ? 'text-muted-foreground'
          : passwordOK
            ? 'text-emerald-600'
            : 'text-red-600'
      "
    >
      {{ $t('signin.policy', { minimum }) }}
    </p>
  </div>
  <div>
    <label for="register-confirm">{{ $t('signin.confirm') }}</label>
    <InputPassword
      id="register-confirm"
      v-model:value="confirmation"
      :disabled="busy"
      autocomplete="new-password"
      size="large"
      :placeholder="$t('signin.confirmHint')"
    >
      <template #prefix
        ><LockKeyhole class="size-4 text-muted-foreground"
      /></template>
    </InputPassword>
    <p v-if="mismatch" class="mt-1 text-xs text-red-600" role="alert">
      {{ $t('signin.mismatch') }}
    </p>
  </div>
</template>
