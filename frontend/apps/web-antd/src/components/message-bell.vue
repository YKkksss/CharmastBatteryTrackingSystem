<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import {
  Bell,
  Check,
  CircleAlert,
  CircleCheckBig,
  LockKeyhole,
  Inbox,
  RotateCw,
} from '@vben/icons';
import {
  Alert,
  Badge,
  Button,
  Drawer,
  Empty,
  Modal,
  Switch,
} from 'ant-design-vue';
import {
  categories,
  getNotifications,
  markRead,
  noticeTime,
  readVersion,
  relatedPage,
  unreadCount,
} from '#/api/core/notifications';
import type { Notice } from '#/api/core/notifications';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { useCatalogLoad } from '#/views/catalog/catalog-state';
const kinds = {
  alert: [CircleAlert, '#cd4141'],
  recovery: [CircleCheckBig, '#0b957c'],
  review: [Inbox, '#2465d1'],
  business: [Check, '#09866d'],
  security: [LockKeyhole, '#ad650e'],
} as const;
const open = ref(false),
  unread = ref(false),
  saving = ref(false);
const router = useRouter();
const { allowsPage } = useStaffPermissions();
const { data, error, loading, reload } = useCatalogLoad(
  unread,
  (onlyUnread, signal) =>
    getNotifications(
      {
        page_size: 8,
        read_state: onlyUnread ? 'unread' : 'all',
      },
      signal,
    ),
);
let timer: ReturnType<typeof setInterval>;
async function mark(id?: string) {
  if (saving.value) return;
  saving.value = true;
  try {
    await markRead(id ? [id] : 'all');
  } finally {
    saving.value = false;
  }
}
function markAll() {
  Modal.confirm({
    title: '将所有未读消息标为已读？',
    content: '包括未在此处展示的历史消息。',
    okText: '全部已读',
    cancelText: '取消',
    onOk: () => mark(),
  });
}
async function go(item?: Notice) {
  if (item && !item.seen) await mark(item.id);
  open.value = false;
  await router.push((item && relatedPage(item, allowsPage)?.path) || '/manage/messages');
}
watch(readVersion, reload);
watch(open, (v) => {
  if (v) reload();
});
onMounted(() => {
  timer = setInterval(() => {
    if (!document.hidden) reload();
  }, 30000);
});
onUnmounted(() => {
  clearInterval(timer);
  unreadCount.value = 0;
});
</script>
<template>
  <button
    class="bell"
    title="最新消息"
    aria-label="最新消息"
    @click="open = true"
  >
    <Badge :count="unreadCount" size="small"><Bell class="size-5" /></Badge>
  </button>
  <Drawer v-model:open="open" title="最新消息" width="min(100vw, 520px)">
    <template #extra
      ><Button type="link" :disabled="!unreadCount || saving" @click="markAll"
        >全部已读</Button
      ></template
    >
    <div class="filters">
      <strong>{{ unreadCount }} 条未读</strong>
      <label>仅未读 <Switch v-model:checked="unread" size="small" /></label>
      <Button type="text" title="刷新消息" :loading="loading" @click="reload"
        ><RotateCw class="size-4"
      /></Button>
    </div>
    <Alert
      v-if="error"
      show-icon
      type="warning"
      message="消息加载失败，请稍后刷新"
    />
    <Empty
      v-else-if="!loading && !data?.items.length"
      class="mt-20"
      :description="unread ? '暂无未读消息' : '暂无消息'"
    />
    <article v-for="item in data?.items" :key="item.id">
      <span :style="{ color: kinds[item.category][1] }"
        ><component :is="kinds[item.category][0]" class="size-5"
      /></span>
      <div class="grow min-w-0">
        <header>
          {{ categories[item.category]
          }}<time>{{ noticeTime(item.created_at) }}</time>
        </header>
        <h3 :class="{ new: !item.seen }">{{ item.title }}</h3>
        <p>{{ item.body }}</p>
        <footer v-if="!item.seen || relatedPage(item, allowsPage)">
          <Button
            v-if="!item.seen"
            :disabled="saving"
            type="link"
            size="small"
            @click="mark(item.id)"
            >标为已读</Button
          >
          <Button
            v-if="relatedPage(item, allowsPage)"
            :disabled="saving"
            type="link"
            size="small"
            @click="go(item)"
            >{{ relatedPage(item, allowsPage)?.label }}</Button
          >
        </footer>
      </div>
    </article>
    <template #footer
      ><Button block type="link" @click="go()">查看全部消息</Button></template
    >
  </Drawer>
</template>
<style scoped>
.bell {
  width: 40px;
  height: 40px;
  display: inline-grid;
  place-items: center;
  border-radius: 50%;
  margin-right: 8px;
  color: hsl(var(--foreground));
}
.bell:hover {
  background: hsl(var(--muted));
}
.filters,
header,
article,
footer {
  display: flex;
  gap: 14px;
  align-items: center;
  flex-wrap: wrap;
}
.filters {
  margin-bottom: 20px;
}
label {
  margin-left: auto;
}
article {
  padding: 22px 0;
  border-top: 1px solid hsl(var(--border));
  align-items: flex-start;
  flex-wrap: nowrap;
}
article > span {
  padding: 10px;
  border-radius: 8px;
  background: color-mix(in srgb, currentColor 10%, transparent);
}
header {
  justify-content: space-between;
  font-size: 12px;
}
header,
p {
  color: hsl(var(--muted-foreground));
}
h3 {
  font-size: 16px;
  font-weight: 600;
  margin: 8px 0;
}
.new:after {
  display: inline-block;
  content: '';
  margin-left: 10px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #3178ee;
  vertical-align: middle;
}
p {
  line-height: 1.75;
  overflow-wrap: anywhere;
}
footer {
  margin-top: 12px;
}
</style>
