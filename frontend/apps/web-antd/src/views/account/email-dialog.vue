<script setup lang="ts">
import { computed, onUnmounted, ref, useId } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { Inbox } from '@vben/icons';

import {
  Alert,
  Button,
  Form,
  FormItem,
  Input,
  InputPassword,
  message,
} from 'ant-design-vue';

import { requestEmailBinding, verifyEmailBinding } from '#/api/core/auth';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

const props = defineProps<{ bound: boolean }>();
const emit = defineEmits<{ saved: [] }>();
const id = useId();
const email = ref('');
const password = ref('');
const challenge = ref('');
const code = ref('');
const sending = ref(false);
const saving = ref(false);
const busy = computed(() => sending.value || saving.value);
const error = ref('');
const seconds = ref(0);
let timer: ReturnType<typeof setInterval> | undefined;
const canSend = computed(
  () =>
    !!email.value.trim() &&
    (!props.bound || !!password.value || !!challenge.value) &&
    !seconds.value &&
    !busy.value,
);
const ready = computed(
  () => !!challenge.value && /^\d{6}$/.test(code.value) && !busy.value,
);

const [Modal, modal] = useVbenModal({
  onBeforeClose: () => !busy.value,
  onClosed() {
    email.value = '';
    editAddress();
  },
  onConfirm: submit,
});

function editAddress() {
  code.value = '';
  password.value = '';
  challenge.value = '';
  error.value = '';
}

function countdown(delay: number) {
  clearInterval(timer);
  seconds.value = delay;
  const deadline = Date.now() + delay * 1000;
  timer = setInterval(() => {
    seconds.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    if (!seconds.value) clearInterval(timer);
  }, 1000);
}

onUnmounted(() => clearInterval(timer));

async function send() {
  if (!canSend.value) return;
  if (props.bound && challenge.value) {
    editAddress();
    return;
  }
  email.value = email.value.trim();
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value)) {
    error.value = $t('account-security.invalidEmail');
    return;
  }
  sending.value = true;
  error.value = '';
  try {
    const result = await requestEmailBinding(
      email.value,
      props.bound ? password.value : undefined,
    );
    password.value = '';
    code.value = '';
    challenge.value = result.challenge;
    countdown(result.resend_after);
  } catch (reason) {
    error.value = getApiMessage(reason, $t('account-security.emailFailed'));
  } finally {
    sending.value = false;
  }
}

async function submit() {
  if (!ready.value) return;
  error.value = '';
  saving.value = true;
  try {
    await verifyEmailBinding(email.value, challenge.value, code.value);
  } catch (reason) {
    error.value = getApiMessage(reason, $t('account-security.emailFailed'));
    return;
  } finally {
    saving.value = false;
  }
  emit('saved');
  await modal.close();
  message.success($t('account-security.emailSaved'));
}

defineExpose({ open: () => modal.open() });
</script>

<template>
  <Modal
    :confirm-disabled="!ready"
    :confirm-text="
      $t(bound ? 'account-security.replace' : 'account-security.verify')
    "
    :fullscreen-button="false"
    :submitting="saving"
    :title="$t(bound ? 'account-security.replace' : 'account-security.bind')"
    centered
    class="w-[min(440px,calc(100vw_-_20px))]"
    content-class="space-y-3 px-4 py-4 sm:px-6"
    open-auto-focus
  >
    <Alert v-if="error" :message="error" role="alert" show-icon type="error" />
    <Form :disabled="busy" class="flex flex-col gap-4" layout="vertical">
      <FormItem
        :html-for="`${id}-email`"
        :label="
          $t(bound ? 'account-security.target' : 'account-security.email')
        "
        class="!mb-0"
        required
      >
        <Input
          :id="`${id}-email`"
          v-model:value="email"
          type="email"
          :maxlength="254"
          autocomplete="email"
          @change="editAddress"
          @press-enter="send"
        />
      </FormItem>
      <FormItem
        v-if="bound && !challenge"
        :html-for="`${id}-password`"
        :label="$t('account-security.currentPassword')"
        class="!mb-0"
        required
      >
        <InputPassword
          :id="`${id}-password`"
          v-model:value="password"
          autocomplete="current-password"
          @press-enter="send"
        />
      </FormItem>
      <FormItem
        :html-for="`${id}-code`"
        :label="$t('account-security.code')"
        class="!mb-0"
        required
      >
        <div class="flex items-center gap-2">
          <Input
            :id="`${id}-code`"
            v-model:value="code"
            class="min-w-0 flex-1"
            inputmode="numeric"
            autocomplete="one-time-code"
            :maxlength="6"
            @press-enter="submit"
          />
          <Button
            class="shrink-0"
            :disabled="!canSend"
            :loading="sending"
            @click="send"
          >
            {{
              seconds
                ? $t('account-security.wait', { seconds })
                : $t(
                    challenge
                      ? 'account-security.resend'
                      : 'account-security.send',
                  )
            }}
          </Button>
        </div>
      </FormItem>
      <p
        v-if="challenge"
        role="status"
        class="break-all text-sm text-muted-foreground"
      >
        {{ $t('account-security.sent', { email }) }}
      </p>
    </Form>
    <template #confirmIcon><Inbox class="size-4" /></template>
  </Modal>
</template>
