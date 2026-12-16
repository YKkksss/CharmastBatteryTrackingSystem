<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted } from 'vue';
import { Plus, RotateCw, Trash2, SquarePen, Play, MessageSquareCode } from '@vben/icons';
import {
  Button,
  Modal,
  Input,
  InputPassword,
  Switch,
  CheckboxGroup,
  Empty,
  Table,
  Tag,
  message,
  Alert,
} from 'ant-design-vue';
import { requestClient } from '#/api/request';
interface Bot {
  id: string;
  name: string;
  enabled: boolean;
  suffix: string;
  topics: string[];
  version: number;
}
interface Log {
  id: string;
  bot_name: string;
  state: string;
  title: string;
  attempts: number;
  detail: string;
  created_at: string;
}
const endpoint = '/notifications/bots';
const names: Record<string, string> = {
  alert: '运行告警',
  recovery: '故障恢复',
  review: '审核待办',
  security: '系统安全',
};
const results: Record<string, string> = {
  sent: '已发送',
  queued: '等待投递',
  failed: '失败',
  cancelled: '已取消',
};
const columns = [
  { title: '发送时间', dataIndex: 'created_at', width: 190 },
  { title: '机器人', dataIndex: 'bot_name', width: 150 },
  { title: '消息内容', dataIndex: 'title' },
  { title: '投递状态', dataIndex: 'state', width: 175 },
];
const bots = ref<Bot[]>([]),
  logs = ref<Log[]>([]);
const form = ref<Bot>(),
  url = ref(''),
  busy = ref(false),
  error = ref(false),
  loading = ref(false);
const enabled = computed(() => bots.value.filter((b) => b.enabled).length);
let timer: ReturnType<typeof setTimeout>,
  closed = false,
  seq = 0;
async function load() {
  const id = ++seq;
  loading.value = true;
  clearTimeout(timer);
  try {
    const data = await requestClient.get<{ bots: Bot[]; logs: Log[] }>(endpoint);
    if (id !== seq) return;
    bots.value = data.bots;
    logs.value = data.logs;
    error.value = false;
  } catch {
    error.value = true;
  } finally {
    if (id === seq) {
      loading.value = false;
      if (!closed)
        timer = setTimeout(load, logs.value.some((l) => l.state === 'queued') ? 4000 : 60000);
    }
  }
}
function edit(bot?: Bot) {
  url.value = '';
  form.value = bot
    ? { ...bot, topics: [...bot.topics] }
    : { id: '', name: '', enabled: true, topics: ['alert', 'recovery'], version: 0, suffix: '' };
}
async function save(bot: Bot, hook = '') {
  if (busy.value) return;
  if (!bot.name.trim() || !bot.topics.length || (!hook && !bot.id))
    return message.warning('请填写名称、地址，并选择消息类型');
  busy.value = true;
  try {
    await requestClient.put(endpoint + (bot.id ? '?bot_id=' + bot.id : ''), {
      name: bot.name,
      enabled: bot.enabled,
      topics: bot.topics,
      version: bot.version,
      url: hook.trim() || null,
    });
    form.value = undefined;
    url.value = '';
    message.success('机器人设置已保存');
    await load();
  } finally {
    busy.value = false;
  }
}
function operate(bot: Bot, action: 'test' | 'remove') {
  const test = action === 'test';
  Modal.confirm({
    title: test ? '发送飞书测试消息？' : '删除机器人？',
    content: test
      ? '将向「' + bot.name + '」所在群发送一条测试卡片。'
      : '「' + bot.name + '」将停止接收消息，已有记录保留。',
    okText: test ? '发送测试' : '确认删除',
    cancelText: '取消',
    okButtonProps: { danger: !test },
    async onOk() {
      await requestClient.post(endpoint + '/' + bot.id + '/' + action + '?version=' + bot.version);
      message.success(test ? '已加入发送队列，请查看投递记录' : '已删除机器人');
      await load();
    },
  });
}
onMounted(load);
onUnmounted(() => {
  closed = true;
  clearTimeout(timer);
});
</script>
<template>
  <div class="channels">
    <div class="line">
      <div class="mark"><MessageSquareCode class="size-6" /></div>
      <div class="grow">
        <h3>飞书机器人</h3>
        <small>已启用 {{ enabled }} / {{ bots.length }}</small>
      </div>
      <Button type="primary" @click="edit()"
        ><template #icon><Plus class="size-4" /></template>添加机器人</Button
      >
    </div>
    <Alert v-if="error" type="error" message="加载失败，请刷新" show-icon />
    <Empty v-else-if="!bots.length && !loading" description="还没有配置机器人" class="my-8" />
    <article v-for="bot in bots" :key="bot.id" :class="{ off: !bot.enabled }">
      <div class="line">
        <b>{{ bot.name }}</b>
        <span class="toggle"
          >{{ bot.enabled ? '已启用' : '已停用' }}
          <Switch
            :disabled="busy"
            :checked="bot.enabled"
            :aria-label="'启用' + bot.name"
            @change="save({ ...bot, enabled: !bot.enabled })"
        /></span>
      </div>
      <small>Webhook · •••• {{ bot.suffix }}</small>
      <div class="line bottom">
        <div class="tags">
          <Tag
            v-for="key in bot.topics"
            :key="key"
            :color="
              bot.enabled
                ? key === 'alert'
                  ? 'orange'
                  : key === 'recovery'
                    ? 'cyan'
                    : 'blue'
                : 'default'
            "
            >{{ names[key] }}</Tag
          >
        </div>
        <div class="actions">
          <Button type="text" :disabled="!bot.enabled" @click="operate(bot, 'test')"
            ><template #icon><Play class="size-4" /></template>测试发送</Button
          >
          <Button type="text" @click="edit(bot)"
            ><template #icon><SquarePen class="size-4" /></template>编辑</Button
          >
          <Button
            danger
            type="text"
            title="删除机器人"
            aria-label="删除机器人"
            @click="operate(bot, 'remove')"
            ><Trash2 class="size-4"
          /></Button>
        </div>
      </div>
    </article>
    <div class="line history">
      <h3>投递记录</h3>
      <small>最近 100 条</small
      ><Button type="text" :loading="loading" title="刷新记录" class="ml-auto" @click="load"
        ><RotateCw class="size-4"
      /></Button>
    </div>
    <Table
      :columns="columns"
      :data-source="logs"
      row-key="id"
      :scroll="{ x: 710 }"
      :pagination="{ pageSize: 8, hideOnSinglePage: true }"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.dataIndex === 'created_at'">{{
          new Date(record.created_at).toLocaleString('zh-CN', { hour12: false })
        }}</template>
        <template v-if="column.dataIndex === 'state'">
          <Tag
            :color="
              record.state === 'sent'
                ? 'success'
                : record.state === 'failed'
                  ? 'error'
                  : record.state === 'queued'
                    ? 'processing'
                    : 'default'
            "
            >{{ results[record.state] }}</Tag
          >
          <small v-if="record.detail" class="block mt-1">{{ record.detail }}</small></template
        >
      </template></Table
    >
    <Modal
      :open="!!form"
      :title="form?.id ? '编辑飞书机器人' : '添加飞书机器人'"
      ok-text="保存"
      cancel-text="取消"
      :confirm-loading="busy"
      @cancel="
        form = undefined;
        url = '';
      "
      @ok="form && save(form, url)"
    >
      <div v-if="form" class="fields">
        <label
          >机器人名称<Input
            v-model:value="form.name"
            placeholder="例如：运维告警群"
            :maxlength="40"
        /></label>
        <label
          >Webhook 地址<InputPassword
            v-model:value="url"
            autocomplete="new-password"
            :placeholder="
              form.id
                ? '留空保留原地址 · 尾号 ' + form.suffix
                : 'https://open.feishu.cn/open-apis/bot/v2/hook/…'
            "
        /></label>
        <div>
          订阅消息<CheckboxGroup
            v-model:value="form.topics"
            class="topics"
            :options="Object.entries(names).map(([value, label]) => ({ value, label }))"
          />
        </div>
        <div class="line">启用机器人<Switch v-model:checked="form.enabled" /></div></div
    ></Modal>
  </div>
</template>
<style scoped>
.channels {
  min-width: 0;
}
.line,
.tags,
.actions,
.toggle {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.mark {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  background: #e5f2ff;
  color: #1767c8;
  border-radius: 8px;
}
h3,
b {
  font-size: 16px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
small,
.toggle {
  font-size: 13px;
  color: hsl(var(--muted-foreground));
}
article {
  padding: 22px 24px;
  margin-top: 20px;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
}
article.off {
  background: hsl(var(--muted) / 40%);
}
article > small {
  display: block;
  margin-top: 6px;
}
.toggle {
  margin-left: auto;
}
.bottom {
  margin-top: 19px;
  justify-content: space-between;
}
.actions {
  gap: 3px;
}
.tags {
  gap: 6px;
}
.tags :deep(.ant-tag) {
  margin: 0;
  padding: 2px 9px;
}
.history {
  margin: 36px 0 16px;
}
.fields {
  display: grid;
  gap: 24px;
  padding: 20px 0 16px;
}
.fields label {
  display: grid;
  gap: 9px;
}
.topics {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  margin-top: 12px;
}
@media (max-width: 650px) {
  article {
    padding: 16px;
  }
  .actions {
    gap: 0;
  }
  .actions :deep(button) {
    padding-inline: 6px;
  }
}
</style>
