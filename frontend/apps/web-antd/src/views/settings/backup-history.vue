<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { RotateCw, Save, Upload } from '@vben/icons';
import { Alert, Button, Input, Modal, Select, Skeleton, Table, Tag, message } from 'ant-design-vue';
import { requestClient } from '#/api/request';

interface Entry {
  id: string;
  start: string;
  point?: string;
  end?: string;
  manual: boolean;
  status: 'failed' | 'running' | 'success';
  size?: number;
  seconds?: number;
  tables?: number;
  rows?: number;
  pages?: number;
  sha256?: string;
  stage: string;
  verified: string[];
  drill?: { status: string; seconds: number; at: string };
  notification?: string;
}
interface History {
  enabled: boolean;
  email: string;
  records: Entry[];
  next: string;
  pending: boolean;
  overdue: boolean;
  bucket: string;
  mail_ready: boolean;
}
const url = '/system/backups';
const data = ref<History>();
const detail = ref<Entry>();
const email = ref('');
const text = ref('');
const filter = ref('');
const loading = ref(false);
const error = ref(false);
const labels = { success: '成功', failed: '失败', running: '进行中' };
const tiers: Record<string, string> = {
  '3h': '每三小时 · 3 天',
  daily: '每日 · 30 天',
  monthly: '每月 · 365 天',
  yearly: '每年 · 长期',
};
const rows = computed(() => data.value?.records ?? []);
const latest = computed(() => rows.value.find((r) => r.status === 'success'));
const drill = computed(() => rows.value.find((r) => r.drill)?.drill);
const pending = computed(
  () => data.value?.pending || rows.value.some((r) => r.status === 'running'),
);
const filtered = computed(() =>
  rows.value.filter(
    (r) =>
      (!filter.value || r.status === filter.value) &&
      (r.id.includes(text.value.trim()) || date(r.start).includes(text.value.trim())),
  ),
);
const columns = [
  { title: '备份时间（北京时间）', key: 'time', width: 192 },
  { title: '结果', key: 'status', width: 100 },
  { title: '归档大小', key: 'size', width: 105 },
  { title: '耗时', key: 'duration', width: 90 },
  { title: '恢复演练', key: 'drill', width: 102 },
  { title: '操作', key: 'action', width: 80 },
];
function date(s?: string) {
  return s
    ? new Date(s.replace(' ', 'T').replace(/([+-]\d\d)$/, '$1:00')).toLocaleString('sv-SE', {
        timeZone: 'Asia/Shanghai',
      })
    : '暂无';
}
function size(n?: number) {
  return n ? (n / 1048576).toFixed(2) + ' MB' : '暂无';
}
let timer: ReturnType<typeof setTimeout>;
let closed = false;
async function load(action = 'read') {
  if (loading.value) return;
  clearTimeout(timer);
  loading.value = true;
  try {
    const result = await (action === 'start'
      ? requestClient.post<History>(url)
      : action === 'email'
        ? requestClient.put<History>(url + '/notification', { email: email.value })
        : requestClient.get<History>(url));
    if (!data.value || action === 'email') email.value = result.email ?? '';
    data.value = result;
    error.value = false;
    if (action === 'email') message.success('通知邮箱已更新');
    if (action === 'start') message.success('备份请求已提交');
  } catch {
    error.value = true;
  } finally {
    loading.value = false;
    if (!closed)
      timer = setTimeout(() => load(), pending.value || action === 'start' ? 3500 : 60000);
  }
}
function start() {
  Modal.confirm({
    title: '立即备份数据库和公开扫码页？',
    content: '加密后归入三小时档，保留 3 天。',
    okText: '开始备份',
    cancelText: '取消',
    onOk: () => load('start'),
  });
}
onMounted(() => load());
onUnmounted(() => {
  closed = true;
  clearTimeout(timer);
});
</script>
<template>
  <div class="backups">
    <Alert v-if="error" type="error" show-icon message="操作未完成，请刷新确认最新状态。" />
    <Skeleton v-if="!data && loading" active />
    <Alert
      v-else-if="data && !data.enabled"
      type="info"
      show-icon
      message="当前环境未接入备份服务"
    />
    <template v-if="data?.enabled">
      <div class="bar">
        <strong>数据库与公开扫码页</strong>
        <Button type="primary" :disabled="pending || loading" @click="start"
          ><template #icon><Upload class="size-4" /></template
          >{{ pending ? '备份中' : '立即备份' }}</Button
        >
      </div>
      <Alert
        v-if="data.overdue || rows[0]?.status === 'failed'"
        type="warning"
        show-icon
        :message="
          data.overdue
            ? '已超过预期备份间隔，请检查定时任务。'
            : '最近一次备份失败：' + rows[0]?.stage
        "
      />
      <div class="stats">
        <div>
          最近成功恢复点<b>{{ date(latest?.point) }}</b>
        </div>
        <div>
          下次计划执行<b>{{ date(data.next) }}</b>
        </div>
        <div>
          最近演练 · {{ drill ? (drill.status === 'success' ? '通过' : '失败') : '未执行'
          }}<b>{{ date(drill?.at) }}</b>
        </div>
      </div>
      <div class="bar">
        <strong>备份历史</strong>
        <Input v-model:value="text" allow-clear placeholder="编号或日期" class="w-44" />
        <Select
          v-model:value="filter"
          class="w-28"
          :options="[
            { value: '', label: '全部状态' },
            ...Object.entries(labels).map(([value, label]) => ({ label, value })),
          ]"
        />
        <Button title="刷新备份记录" :loading="loading" @click="load()"
          ><template #icon><RotateCw class="size-4" /></template
        ></Button>
      </div>
      <Table
        :columns="columns"
        :data-source="filtered"
        row-key="id"
        size="middle"
        :scroll="{ x: 669 }"
        :pagination="{ pageSize: 10, hideOnSinglePage: true }"
      >
        <template #bodyCell="{ column, record: r }">
          <template v-if="column.key === 'time'"
            >{{ date(r.start)
            }}<small
              >{{ r.manual ? '手动' : '计划任务' }} · {{ r.verified.length }} 档回读通过</small
            ></template
          >
          <Tag
            v-if="column.key === 'status'"
            :color="
              r.status === 'success' ? 'success' : r.status === 'failed' ? 'error' : 'processing'
            "
            >{{ labels[r.status as Entry['status']] }}</Tag
          >
          <template v-if="column.key === 'size'">{{ size(r.size) }}</template>
          <template v-if="column.key === 'duration'">{{
            r.seconds == null ? '进行中' : r.seconds + ' 秒'
          }}</template>
          <template v-if="column.key === 'drill'">{{
            r.drill ? (r.drill.status === 'success' ? '通过' : '失败') : '未演练'
          }}</template>
          <Button
            v-if="column.key === 'action'"
            type="link"
            size="small"
            @click="detail = r as Entry"
            >详情</Button
          >
        </template>
      </Table>
      <div class="bar">
        <strong>失败通知</strong>
        <Input
          v-model:value="email"
          type="email"
          class="w-64"
          allow-clear
          placeholder="接收通知的邮箱"
        />
        <Button :loading="loading" :disabled="email === data.email" @click="load('email')"
          ><template #icon><Save class="size-4" /></template>保存</Button
        >
      </div>
      <small v-if="!data.mail_ready">邮件告警未启用，服务器尚未配置通知模板。</small>
      <Modal :open="!!detail" title="备份详情" :footer="null" @cancel="detail = undefined">
        <dl v-if="detail">
          <dt>备份编号</dt>
          <dd>{{ detail.id }}</dd>
          <dt>状态</dt>
          <dd>{{ detail.stage }} · {{ labels[detail.status] }}</dd>
          <dt>恢复点</dt>
          <dd>{{ date(detail.point) }}</dd>
          <dt>备份桶</dt>
          <dd>{{ data.bucket }}</dd>
          <dt>归档与保留</dt>
          <dd>
            <div v-for="t in detail.verified" :key="t">{{ tiers[t] }} · backups/{{ t }}/</div>
          </dd>
          <dt>数据范围</dt>
          <dd>
            {{ detail.tables ?? 0 }} 张表 · {{ detail.rows ?? 0 }} 行 ·
            {{ detail.pages ?? 0 }} 个文件及链接
          </dd>
          <dt>密文 SHA-256</dt>
          <dd>{{ detail.sha256 || '暂无' }}</dd>
          <dt>隔离恢复</dt>
          <dd>
            {{
              detail.drill
                ? date(detail.drill.at) +
                  ' · ' +
                  (detail.drill.status === 'success' ? '通过' : '失败') +
                  ' · ' +
                  detail.drill.seconds +
                  ' 秒'
                : '未演练'
            }}
          </dd>
          <template v-if="detail.notification"
            ><dt>失败通知</dt>
            <dd>{{ detail.notification }}</dd></template
          >
        </dl>
      </Modal>
    </template>
  </div>
</template>
<style scoped>
.backups {
  display: grid;
  gap: 18px;
  grid-template-columns: minmax(0, 1fr);
}
.bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
strong {
  margin-right: auto;
}
.stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
  gap: 16px;
  padding: 18px;
  background: hsl(var(--muted) / 50%);
  border-radius: 6px;
  color: hsl(var(--muted-foreground));
}
b,
small {
  display: block;
  margin-top: 5px;
}
b {
  color: hsl(var(--foreground));
  font-variant-numeric: tabular-nums;
}
small,
dt {
  color: hsl(var(--muted-foreground));
}
dl {
  display: grid;
  grid-template-columns: 100px minmax(0, 1fr);
  gap: 16px;
  margin: 24px 0;
}
dd {
  overflow-wrap: anywhere;
  margin: 0;
}
</style>
