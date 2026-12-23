<script setup lang="ts">
import type { InvitationRecord } from '#/api/core/platform';
import { ref } from 'vue';
import { useVbenDrawer } from '@vben/common-ui';
import { Copy, History, RotateCw } from '@vben/icons';
import {
  Button,
  Pagination,
  Popconfirm,
  Table,
  Tag,
  message,
} from 'ant-design-vue';
import dayjs from 'dayjs';
import { invitationRecords, revokeInvitation } from '#/api/core/platform';
import { useMemberAccess } from './use-member-access';

const emit = defineEmits<{ copy: [url: string] }>();
const { canAssign } = useMemberAccess();
const rows = ref<InvitationRecord[]>([]);
const page = ref(1);
const total = ref(0);
const loading = ref(false);
const revoking = ref('');
const statuses = {
  pending: ['待注册', 'processing'],
  used: ['已注册', 'success'],
  expired: ['已过期', 'default'],
  revoked: ['已作废', 'default'],
  inactive: ['发起人无权限', 'warning'],
} as const;
const delivery = {
  none: '仅链接',
  sent: '邮件已发送',
  failed: '邮件发送失败',
  sending: '发送中',
};
const columns = [
  { title: '邀请链接', key: 'link', width: 204 },
  { title: '受邀邮箱 / 角色', key: 'recipient', width: 206 },
  { title: '邀请发起人', dataIndex: 'issuer', width: 126 },
  { title: '发起时间 / 过期时间', key: 'time', width: 196 },
  { title: '邀请状态', key: 'status', width: 140 },
  { title: '操作', key: 'actions', width: 80 },
];
const [Drawer, drawerApi] = useVbenDrawer({
  onOpenChange(open) {
    if (open) void load(1);
    else rows.value = [];
  },
});
async function load(target: number) {
  if (loading.value) return;
  loading.value = true;
  try {
    const records = await invitationRecords(target);
    rows.value = records.items;
    total.value = records.total;
    page.value = target;
  } finally {
    loading.value = false;
  }
}
async function revoke(id: string) {
  if (revoking.value) return;
  revoking.value = id;
  try {
    await revokeInvitation(id);
    message.success('邀请已作废');
  } finally {
    revoking.value = '';
    await load(page.value);
  }
}
function time(value: string | null) {
  return value ? dayjs(value).format('YYYY-MM-DD HH:mm:ss') : '未记录';
}
</script>
<template>
  <Button @click="drawerApi.open()"
    ><template #icon><History class="size-4" /></template>邀请记录</Button
  >
  <Drawer
    title="邀请记录"
    placement="right"
    close-icon-placement="right"
    class="w-[1020px] max-w-full"
    :show-confirm-button="false"
    :z-index="990"
    cancel-text="关闭"
    content-class="p-4 sm:px-6"
  >
    <div class="mb-4 flex items-center justify-between">
      <span class="text-muted-foreground">共 {{ total }} 条邀请</span>
      <Button :loading="loading" :disabled="!!revoking" @click="load(page)"
        ><template #icon><RotateCw class="size-4" /></template>刷新</Button
      >
    </div>
    <Table
      row-key="id"
      :columns="columns"
      :data-source="rows"
      :loading="loading"
      :pagination="false"
      :scroll="{ x: 952 }"
      class="break-all"
    >
      <template #bodyCell="{ column, record: item }">
        <template v-if="column.key === 'link'">
          <div v-if="item.url && canAssign(item.role)" class="flex items-center gap-2">
            <span class="min-w-0 truncate select-all" :title="item.url">{{
              item.url
            }}</span>
            <Button
              type="text"
              size="small"
              class="shrink-0 text-primary"
              title="复制链接"
              aria-label="复制链接"
              @click="emit('copy', item.url)"
            >
              <template #icon><Copy class="size-4" /></template>
            </Button>
          </div>
          <span v-else class="font-mono text-muted-foreground"
            >#{{ item.id.slice(0, 8) }}</span
          >
          <div
            class="mt-1 text-xs"
            :class="
              item.delivery === 'failed'
                ? 'text-red-500'
                : 'text-muted-foreground'
            "
          >
            {{ delivery[item.delivery as InvitationRecord['delivery']] }}
          </div>
        </template>
        <template v-else-if="column.key === 'recipient'">
          <div class="mb-1">{{ item.email || '不限邮箱' }}</div>
          <Tag :color="item.role === 'admin' ? 'gold' : 'blue'">{{
            item.role === 'admin' ? '管理员' : '维护专员'
          }}</Tag>
        </template>
        <template v-else-if="column.key === 'time'">
          <div class="tabular-nums">{{ time(item.created_at) }}</div>
          <div class="mt-1 text-xs tabular-nums text-muted-foreground">
            {{ time(item.expires_at) }} 到期
          </div>
        </template>
        <template v-else-if="column.key === 'status'">
          <Tag
            :color="statuses[item.status as InvitationRecord['status']][1]"
            >{{ statuses[item.status as InvitationRecord['status']][0] }}</Tag
          >
          <div
            v-if="item.registered_user"
            class="mt-1 text-xs text-muted-foreground"
          >
            {{ item.registered_user }}
          </div>
        </template>
        <template v-else-if="column.key === 'actions'">
          <Popconfirm
            v-if="canAssign(item.role) && ['pending', 'inactive'].includes(item.status)"
            title="作废后此链接将立即失效，确认作废？"
            ok-text="确认作废"
            cancel-text="取消"
            placement="left"
            @confirm="revoke(item.id)"
          >
            <Button
              type="link"
              danger
              size="small"
              :loading="revoking === item.id"
              :disabled="!!revoking"
              >作废</Button
            >
          </Popconfirm>
          <span v-else class="text-muted-foreground">—</span>
        </template>
      </template>
    </Table>
    <Pagination
      v-if="total > 10"
      class="mt-5 flex justify-end"
      :current="page"
      :disabled="loading || !!revoking"
      :page-size="10"
      :total="total"
      :show-size-changer="false"
      @change="load"
    />
  </Drawer>
</template>
