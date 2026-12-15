<script setup lang="ts">
import { ref } from 'vue';
import { Inbox, Copy } from '@vben/icons';
import { Button, Input, Modal, message } from 'ant-design-vue';
import { inviteStaff } from '#/api/core/platform';
import { displayTime } from '../catalog/catalog-state';
const visible = ref(false),
  email = ref(''),
  busy = ref(false),
  link = ref(''),
  expires = ref('');
function open() {
  email.value = '';
  link.value = '';
  visible.value = true;
}
async function generate() {
  if (busy.value || !email.value.trim() || link.value) return;
  busy.value = true;
  try {
    const result = await inviteStaff(email.value.trim());
    const url = new URL('/auth/login', location.origin);
    url.hash = 'invite=' + result.token;
    link.value = url.href;
    expires.value = displayTime(result.expires_at);
  } finally {
    busy.value = false;
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(link.value);
    message.success('邀请链接已复制');
  } catch {
    message.warning('请选中邀请链接后手动复制');
  }
}
</script>
<template>
  <Button @click="open"
    ><template #icon><Inbox class="size-4" /></template>邀请成员</Button
  >
  <Modal
    v-model:open="visible"
    title="邀请维护专员"
    :confirm-loading="busy"
    :ok-text="link ? '完成' : '生成邀请链接'"
    :ok-button-props="{ disabled: !email.trim() }"
    cancel-text="取消"
    centered
    @ok="link ? (visible = false) : generate()"
  >
    <div class="grid gap-3 py-4">
      <label
        >受邀邮箱<Input
          v-model:value="email"
          type="email"
          :disabled="busy || !!link"
          :maxlength="254"
          @press-enter="generate"
      /></label>
      <template v-if="link"
        ><Input
          :value="link"
          readonly
          aria-label="邀请链接"
          @focus="($event.target as HTMLInputElement).select()"
        />
        <div class="flex gap-3">
          <Button @click="copy"
            ><template #icon><Copy class="size-4" /></template>复制链接</Button
          >
          <Button
            :href="
              'mailto:' +
              encodeURIComponent(email.trim()) +
              '?subject=' +
              encodeURIComponent('员工注册邀请') +
              '&body=' +
              encodeURIComponent(
                '请用此邮箱完成注册，有效期至 ' + expires + '。\n' + link,
              )
            "
            ><template #icon><Inbox class="size-4" /></template
            >打开邮件客户端</Button
          >
        </div>
        <p>仅限该邮箱使用一次，有效期至 {{ expires }}。</p></template
      >
      <p v-else>再次邀请同一邮箱会使旧链接失效。邮箱验证通过后账号自动启用。</p>
    </div>
  </Modal>
</template>
