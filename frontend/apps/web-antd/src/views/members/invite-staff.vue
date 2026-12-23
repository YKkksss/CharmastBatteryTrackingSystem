<script setup lang="ts">
import type { InvitationResult } from '#/api/core/platform';
import type { AssignableRole } from '#/api/core/members';
import { ref } from 'vue';
import { Copy, Inbox } from '@vben/icons';
import { useMediaQuery } from '@vueuse/core';
import {
  Alert,
  Button,
  DatePicker,
  Input,
  Modal,
  Select,
  message,
} from 'ant-design-vue';
import dayjs from 'dayjs';
import { invitationDefaults, inviteStaff } from '#/api/core/platform';
import InvitationHistory from './invitation-history.vue';
import { useMemberAccess } from './use-member-access';

const { canAssign, roleOptions } = useMemberAccess();
const visible = ref(false);
const email = ref('');
const role = ref<AssignableRole>('editor');
const expires = ref(dayjs());
const custom = ref(false);
const busy = ref(false);
const result = ref<InvitationResult>();
const format = 'YYYY-MM-DD HH:mm:ss';
const compact = useMediaQuery('(max-width: 520px)');
function chooseDate(value: string) {
  expires.value = dayjs(value);
  custom.value = true;
}

async function open() {
  if (busy.value) return;
  busy.value = true;
  try {
    const policy = await invitationDefaults();
    if (!policy.enabled) {
      message.warning('邀请注册已关闭，请在系统设置的“注册与邀请”中开启。');
      return;
    }
    email.value = '';
    role.value = 'editor';
    result.value = undefined;
    custom.value = false;
    expires.value = dayjs().add(policy.invite_hours, 'hour');
    visible.value = true;
  } finally {
    busy.value = false;
  }
}
async function generate() {
  if (busy.value || result.value || !canAssign(role.value)) return;
  const recipient = email.value.trim();
  if (recipient && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(recipient)) {
    message.warning('请填写有效的邮箱地址或留空');
    return;
  }
  if (!expires.value?.isValid() || !expires.value.isAfter(dayjs())) {
    message.warning('过期时间必须晚于当前时间');
    return;
  }
  busy.value = true;
  try {
    result.value = await inviteStaff(
      role.value,
      recipient || undefined,
      custom.value ? expires.value.toISOString() : undefined,
    );
  } finally {
    busy.value = false;
  }
}
async function copy(url: string) {
  try {
    await navigator.clipboard.writeText(url);
    message.success('邀请链接已复制');
  } catch {
    message.warning('请选中邀请链接后手动复制');
  }
}
</script>

<template>
  <InvitationHistory @copy="copy" />
  <Button :loading="busy && !visible" @click="open">
    <template #icon><Inbox class="size-4" /></template>邀请成员
  </Button>
  <Modal
    v-model:open="visible"
    :width="496"
    centered
    :mask-closable="false"
    :closable="!busy"
    :keyboard="!busy"
  >
    <template #title>
      <div class="flex items-center gap-2">
        <Inbox class="size-5 text-primary" />邀请成员
      </div>
    </template>
    <div v-if="!result" class="grid gap-5 py-5">
      <div class="grid gap-2">
        <label for="invitation-role" class="font-medium">邀请成员角色</label>
        <Select
          id="invitation-role"
          v-model:value="role"
          :options="roleOptions"
          :disabled="busy || roleOptions.length < 2"
        />
      </div>
      <div class="grid gap-2">
        <label for="invitation-email" class="font-medium"
          >受邀邮箱
          <span class="text-xs text-muted-foreground">选填</span></label
        >
        <Input
          id="invitation-email"
          v-model:value="email"
          type="email"
          :disabled="busy"
          :maxlength="254"
          allow-clear
          placeholder="留空仅生成链接，填写后同时发送邮件"
        />
      </div>
      <div class="grid gap-2">
        <label for="invitation-expiry" class="font-medium">过期时间</label>
        <Input
          v-if="compact"
          id="invitation-expiry"
          type="datetime-local"
          :disabled="busy"
          :value="expires.format('YYYY-MM-DDTHH:mm')"
          @update:value="chooseDate"
        />
        <DatePicker
          v-else
          id="invitation-expiry"
          v-model:value="expires"
          :format="format"
          show-time
          :disabled="busy"
          :allow-clear="false"
          :disabled-date="(date) => date.isBefore(dayjs(), 'day')"
          @change="custom = true"
        />
      </div>
      <Alert
        show-icon
        :type="role === 'admin' ? 'warning' : 'info'"
        :message="
          email.trim()
            ? '仅限该邮箱注册一次。重新邀请同一邮箱会使旧链接失效。'
            : role === 'admin'
              ? '任何获得链接的人都能注册为管理员。建议指定受邀邮箱。'
              : '链接仅限使用一次，持有人验证邮箱后即可注册为维护专员。'
        "
      />
    </div>
    <div v-else class="grid min-w-0 gap-4 py-5">
      <Alert
        show-icon
        :type="result.delivery === 'failed' ? 'warning' : 'success'"
        :message="
          result.delivery === 'failed'
            ? '邀请邮件发送失败，请手动分享链接'
            : result.delivery === 'sent'
              ? '邀请邮件已发送'
              : '邀请链接已生成'
        "
        :description="email.trim() || undefined"
      />
      <div class="grid min-w-0 gap-2">
        <label for="invitation-link" class="font-medium">邀请注册链接</label>
        <Input.TextArea
          id="invitation-link"
          :value="result.url"
          readonly
          :auto-size="{ minRows: 2 }"
          @focus="($event.target as HTMLTextAreaElement).select()"
        />
        <p class="text-xs text-muted-foreground">
          {{ role === 'admin' ? '管理员' : '维护专员' }} ·
          {{ dayjs(result.expires_at).format(format) }} 到期
        </p>
      </div>
    </div>
    <template #footer>
      <Button :disabled="busy" @click="visible = false">{{
        result ? '完成' : '取消'
      }}</Button>
      <Button v-if="result" type="primary" @click="copy(result.url)"
        ><template #icon><Copy class="size-4" /></template>复制链接</Button
      >
      <Button v-else type="primary" :loading="busy" @click="generate"
        >生成邀请</Button
      >
    </template>
  </Modal>
</template>
