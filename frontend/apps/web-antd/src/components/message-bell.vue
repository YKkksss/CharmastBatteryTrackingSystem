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
import { Alert, Badge, Button, Drawer, Empty, Pagination, Select, Switch } from 'ant-design-vue';
import { requestClient } from '#/api/request';
const kinds = {
  alert: ['运行告警', CircleAlert, '#cd4141'],
  recovery: ['故障恢复', CircleCheckBig, '#0b957c'],
  review: ['审核待办', Inbox, '#2465d1'],
  result: ['处理结果', Check, '#09866d'],
  security: ['系统安全', LockKeyhole, '#ad650e'],
} as const;
interface Notice {
  id: string;
  topic: keyof typeof kinds;
  title: string;
  body: string;
  seen: boolean;
  created_at: string;
}
interface Feed {
  total: number;
  unread: number;
  items: Notice[];
}
const open = ref(false),
  unread = ref(false),
  topic = ref('all'),
  page = ref(1),
  data = ref<Feed>(),
  failed = ref(false);
const router = useRouter();
let timer: ReturnType<typeof setInterval>,
  seq = 0;
async function load() {
  const id = ++seq;
  try {
    const res = await requestClient.get<Feed>('/notifications', {
      params: { topic: topic.value, page: page.value, unread: unread.value },
    });
    if (id !== seq) return;
    data.value = res;
    failed.value = false;
    if (page.value > 1 && !res.items.length) page.value = 1;
  } catch {
    if (id === seq) failed.value = true;
  }
}
async function mark(id?: string) {
  await requestClient.post('/notifications/read' + (id ? '?notice_id=' + id : ''));
  await load();
}
async function review(item: Notice) {
  if (!item.seen) await mark(item.id);
  open.value = false;
  await router.push('/manage/reviews');
}
watch([topic, unread], () => {
  page.value = 1;
});
watch([topic, unread, page, open], () => load());
onMounted(() => {
  load();
  timer = setInterval(() => {
    if (!document.hidden) load();
  }, 30000);
});
onUnmounted(() => clearInterval(timer));
</script>
<template>
  <button class="bell" title="消息中心" aria-label="消息中心" @click="open = true">
    <Badge :count="data?.unread" size="small"><Bell class="size-5" /></Badge>
  </button>
  <Drawer v-model:open="open" title="消息中心" width="min(100vw, 590px)">
    <template #extra
      ><Button type="link" :disabled="!data?.unread" @click="mark()">全部已读</Button></template
    >
    <div class="filters">
      <Select
        v-model:value="topic"
        style="width: 130px"
        :options="[
          { label: '全部消息', value: 'all' },
          ...Object.entries(kinds).map(([value, k]) => ({ value, label: k[0] })),
        ]"
      />
      <label>仅未读 <Switch v-model:checked="unread" size="small" /></label>
      <Button type="text" title="刷新消息" @click="load"><RotateCw class="size-4" /></Button>
    </div>
    <Alert v-if="failed" show-icon type="warning" message="消息加载失败，请稍后刷新" />
    <Empty
      v-else-if="!data?.items.length"
      class="mt-20"
      :description="unread ? '暂无未读消息' : '暂无消息'"
    />
    <article v-for="item in data?.items" :key="item.id">
      <span :style="{ color: kinds[item.topic][2] }"
        ><component :is="kinds[item.topic][1]" class="size-5"
      /></span>
      <div class="grow min-w-0">
        <header>
          {{ kinds[item.topic][0]
          }}<time>{{ new Date(item.created_at).toLocaleString('zh-CN', { hour12: false }) }}</time>
        </header>
        <h3 :class="{ new: !item.seen }">{{ item.title }}</h3>
        <p>{{ item.body }}</p>
        <footer v-if="!item.seen || item.topic === 'review'">
          <Button v-if="!item.seen" type="link" size="small" @click="mark(item.id)"
            >标为已读</Button
          >
          <Button v-if="item.topic === 'review'" type="link" size="small" @click="review(item)"
            >前往审核中心</Button
          >
        </footer>
      </div>
    </article>
    <Pagination
      v-model:current="page"
      :total="data?.total"
      :page-size="12"
      :show-size-changer="false"
      hide-on-single-page
      class="mt-5"
      size="small"
    />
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
