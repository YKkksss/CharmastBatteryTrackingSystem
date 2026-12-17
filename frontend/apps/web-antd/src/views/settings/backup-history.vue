<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { useMediaQuery } from '@vueuse/core';
import {
  CircleCheckBig,
  History,
  InspectionPanel,
  MailCheck,
  RotateCw,
  Save,
  Search,
  Upload,
} from '@vben/icons';
import {
  Alert,
  Button,
  Input,
  Modal,
  Select,
  Skeleton,
  Table,
  Tag,
  message,
} from 'ant-design-vue';
import { requestClient } from '#/api/request';
import CatalogPagination from '../catalog/catalog-pagination.vue';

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
const page = ref(1);
const pageSize = ref(5);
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
      (r.id.includes(text.value.trim()) ||
        date(r.start).includes(text.value.trim())),
  ),
);
const visibleRows = computed(() => {
  const offset = (page.value - 1) * pageSize.value;
  return filtered.value.slice(offset, offset + pageSize.value);
});
watch([text, filter], () => {
  page.value = 1;
});
watch(
  () => filtered.value.length,
  (count) => {
    page.value = Math.min(
      page.value,
      Math.max(1, Math.ceil(count / pageSize.value)),
    );
  },
);
function changePage(next: number, size: number) {
  page.value = size === pageSize.value ? next : 1;
  pageSize.value = size;
}
const compact = useMediaQuery('(max-width: 767px)');
const compactColumns = [
  { title: '备份时间', key: 'time' },
  { title: '结果', key: 'status', width: 78 },
  { title: '操作', key: 'action', width: 66 },
];
const columns = [
  { title: '备份时间（北京时间）', key: 'time', width: 192 },
  { title: '触发方式', key: 'trigger', width: 98 },
  { title: '结果', key: 'status', width: 100 },
  { title: '回读验证', key: 'verified', width: 105 },
  { title: '归档大小', key: 'size', width: 105 },
  { title: '耗时', key: 'duration', width: 90 },
  { title: '恢复演练', key: 'drill', width: 102 },
  { title: '操作', key: 'action', width: 80 },
];
function date(s?: string) {
  return s
    ? new Date(
        s.replace(' ', 'T').replace(/([+-]\d\d)$/, '$1:00'),
      ).toLocaleString('sv-SE', {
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
        ? requestClient.put<History>(url + '/notification', {
            email: email.value,
          })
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
      timer = setTimeout(
        () => load(),
        pending.value || action === 'start' ? 3500 : 60000,
      );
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
    <Alert
      v-if="error"
      type="error"
      show-icon
      message="操作未完成，请刷新确认最新状态。"
    />
    <Skeleton v-if="!data && loading" active />
    <Alert
      v-else-if="data && !data.enabled"
      type="info"
      show-icon
      message="当前环境未接入备份服务"
    />
    <template v-if="data?.enabled">
      <div class="bar">
        <h3>数据库与公开扫码页</h3>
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
          <CircleCheckBig class="metric-icon" />
          <span>最近成功恢复点</span>
          <b>{{ date(latest?.point) }}</b>
        </div>
        <div>
          <History class="metric-icon" />
          <span>下次计划执行</span>
          <b>{{ date(data.next) }}</b>
        </div>
        <div>
          <InspectionPanel class="metric-icon" />
          <span
            >最近恢复演练
            <Tag
              v-if="drill"
              :color="drill.status === 'success' ? 'success' : 'error'"
              >{{ drill.status === 'success' ? '通过' : '失败' }}</Tag
            >
          </span>
          <b>{{ drill ? date(drill.at) : '未执行' }}</b>
        </div>
      </div>
      <div class="bar history">
        <h3>备份历史</h3>
        <div class="filters">
          <Input
            v-model:value="text"
            allow-clear
            placeholder="搜索备份编号或日期"
            aria-label="搜索备份编号或日期"
          >
            <template #prefix
              ><Search class="size-4 text-muted-foreground"
            /></template>
          </Input>
          <Select
            v-model:value="filter"
            aria-label="备份状态"
            :options="[
              { value: '', label: '全部状态' },
              ...Object.entries(labels).map(([value, label]) => ({
                label,
                value,
              })),
            ]"
          />
          <Button
            title="刷新备份记录"
            aria-label="刷新备份记录"
            :loading="loading"
            @click="load()"
            ><template #icon><RotateCw class="size-4" /></template
          ></Button>
        </div>
      </div>
      <div class="records">
        <Table
          :columns="compact ? compactColumns : columns"
          :data-source="visibleRows"
          row-key="id"
          size="middle"
          :scroll="{ x: compact ? '100%' : 820 }"
          :pagination="false"
        >
          <template #bodyCell="{ column, record: r }">
            <template v-if="column.key === 'time'">{{
              date(r.start)
            }}</template>
            <template v-if="column.key === 'trigger'">{{
              r.manual ? '手动' : '计划任务'
            }}</template>
            <template v-if="column.key === 'verified'">{{
              r.verified.length ? r.verified.length + ' 档通过' : '暂无'
            }}</template>
            <Tag
              v-if="column.key === 'status'"
              :color="
                r.status === 'success'
                  ? 'success'
                  : r.status === 'failed'
                    ? 'error'
                    : 'processing'
              "
              >{{ labels[r.status as Entry['status']] }}</Tag
            >
            <template v-if="column.key === 'size'">{{ size(r.size) }}</template>
            <template v-if="column.key === 'duration'">{{
              r.seconds == null
                ? r.status === 'running'
                  ? '进行中'
                  : '暂无'
                : r.seconds + ' 秒'
            }}</template>
            <template v-if="column.key === 'drill'">
              <Tag
                v-if="r.drill"
                :color="r.drill.status === 'success' ? 'success' : 'error'"
                >{{ r.drill.status === 'success' ? '通过' : '失败' }}</Tag
              >
              <span v-else class="text-muted-foreground">未演练</span>
            </template>
            <Button
              v-if="column.key === 'action'"
              type="link"
              size="small"
              @click="detail = r as Entry"
              >详情</Button
            >
          </template>
        </Table>
        <CatalogPagination
          :current="page"
          :page-size="pageSize"
          :sizes="['5', '10', '20', '50']"
          :total="filtered.length"
          @change="changePage"
        />
      </div>
      <div class="notification">
        <h3><MailCheck class="size-5 text-primary" />失败通知</h3>
        <div class="email">
          <Input
            v-model:value="email"
            type="email"
            aria-label="接收通知的邮箱"
            allow-clear
            placeholder="接收通知的邮箱"
          />
          <Button
            type="primary"
            :loading="loading"
            :disabled="email === data.email"
            @click="load('email')"
            ><template #icon><Save class="size-4" /></template>保存</Button
          >
        </div>
        <small v-if="!data.mail_ready"
          >邮件告警未启用，服务器尚未配置通知模板。</small
        >
      </div>
      <Modal
        :open="!!detail"
        title="备份详情"
        :footer="null"
        @cancel="detail = undefined"
      >
        <dl v-if="detail">
          <dt>备份编号</dt>
          <dd>{{ detail.id }}</dd>
          <dt>发起时间</dt>
          <dd>
            {{ date(detail.start) }} · {{ detail.manual ? '手动' : '计划任务' }}
          </dd>
          <dt>归档大小</dt>
          <dd>{{ size(detail.size) }}</dd>
          <dt>耗时</dt>
          <dd>
            {{ detail.seconds == null ? '暂无' : detail.seconds + ' 秒' }}
          </dd>
          <dt>状态</dt>
          <dd>{{ detail.stage }} · {{ labels[detail.status] }}</dd>
          <dt>恢复点</dt>
          <dd>{{ date(detail.point) }}</dd>
          <dt>备份桶</dt>
          <dd>{{ data.bucket }}</dd>
          <dt>归档与保留</dt>
          <dd>
            <div v-for="t in detail.verified" :key="t">
              {{ tiers[t] }} · backups/{{ t }}/
            </div>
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
  gap: 16px;
  grid-template-columns: minmax(0, 1fr);
  padding: 24px 28px 28px;
}
.bar,
.notification {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}
h3 {
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 16px;
  font-weight: 600;
}
.stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  background: hsl(var(--muted) / 55%);
  border-radius: 8px;
  padding: 20px 0;
}
.stats > div {
  display: grid;
  grid-template-columns: auto 1fr;
  align-items: center;
  gap: 4px 14px;
  padding: 0 24px;
}
.stats > div + div {
  border-left: 1px solid var(--rule);
}
.metric-icon {
  grid-row: span 2;
  width: 38px;
  height: 38px;
  padding: 9px;
  border-radius: 8px;
  color: var(--ink);
  background: color-mix(in srgb, currentColor 9%, transparent);
}
.stats > div:first-child .metric-icon {
  color: #0d9488;
}
.stats > div:last-child .metric-icon {
  color: #b7791f;
}
.stats span {
  min-height: 22px;
  display: flex;
  align-items: center;
  gap: 8px;
  color: hsl(var(--muted-foreground));
}
.stats b {
  font-size: 16px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.history {
  margin-top: 10px;
}
.filters,
.email {
  display: grid;
  align-items: center;
  gap: 10px;
  width: min(100%, 440px);
  grid-template-columns: minmax(0, 1fr) 116px 32px;
}
.records {
  min-width: 0;
  border: 1px solid var(--rule);
  border-radius: 8px;
  overflow: hidden;
  font-variant-numeric: tabular-nums;
}
.records :deep(.catalog-pagination) {
  border-top: none;
}
.backups :deep(.ant-tag) {
  margin-inline-end: 0;
}
.notification {
  margin-top: 8px;
  padding-top: 22px;
  border-top: 1px solid var(--rule);
}
.email {
  grid-template-columns: minmax(0, 1fr) auto;
}
.notification small {
  width: 100%;
}
@media (width < 1100px) {
  .stats > div {
    padding: 0 12px;
    column-gap: 9px;
  }
}
@media (width < 990px) {
  .stats {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
    padding: 16px;
  }
  .stats > div,
  .stats > div + div {
    padding: 0;
    border: none;
  }
}
@media (width < 600px) {
  .backups {
    padding: 16px;
  }
  .filters {
    grid-template-columns: 1fr 32px;
  }
  .filters > :first-child {
    grid-column: 1 / -1;
  }
  .records :deep(.catalog-pagination) {
    padding-inline: 8px;
  }
  .records :deep(.ant-pagination) {
    justify-content: center;
  }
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
