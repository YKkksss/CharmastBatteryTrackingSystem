<script lang="ts" setup>
import type { VbenFormSchema } from '@vben/common-ui';

import { computed, markRaw } from 'vue';

import { AuthenticationLogin, SliderCaptcha, z } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { Alert } from 'ant-design-vue';

import { useAuthStore } from '#/store';

defineOptions({ name: 'Login' });

const authStore = useAuthStore();
const formSchema = computed((): VbenFormSchema[] => [
  {
    component: 'VbenInput',
    componentProps: {
      autocomplete: 'username',
      placeholder: $t('authentication.usernameTip'),
    },
    fieldName: 'username',
    label: $t('authentication.username'),
    rules: z
      .string()
      .trim()
      .min(1, $t('authentication.usernameTip'))
      .regex(
        /^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/,
        $t('page.auth.usernameFormat'),
      ),
  },
  {
    component: 'VbenInputPassword',
    componentProps: {
      autocomplete: 'current-password',
      placeholder: $t('authentication.passwordTip'),
    },
    fieldName: 'password',
    label: $t('authentication.password'),
    rules: z.string().min(1, { message: $t('authentication.passwordTip') }),
  },
  {
    component: markRaw(SliderCaptcha),
    defaultValue: false,
    fieldName: 'captcha',
    rules: z.boolean().refine((passed) => passed, {
      message: $t('authentication.verifyRequiredTip'),
    }),
  },
]);

function handleSubmit(values: Record<string, unknown>) {
  const { captcha, password, username } = values;
  if (
    captcha === true &&
    typeof password === 'string' &&
    typeof username === 'string'
  ) {
    return authStore.authLogin({ password, username: username.trim() });
  }
}
</script>

<template>
  <div>
    <Alert
      v-if="authStore.sessionError"
      :message="authStore.sessionError"
      class="mb-4"
      show-icon
      type="error"
    />
    <AuthenticationLogin
      :form-schema="formSchema"
      :loading="authStore.loginLoading"
      :title="$t('page.auth.login')"
      :show-code-login="false"
      :show-forget-password="false"
      :show-qrcode-login="false"
      :show-register="false"
      :show-remember-me="false"
      :show-third-party-login="false"
      @submit="handleSubmit"
    />
  </div>
</template>
