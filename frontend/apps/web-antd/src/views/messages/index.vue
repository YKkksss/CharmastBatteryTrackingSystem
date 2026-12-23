<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useMediaQuery } from '@vueuse/core';
import {
  ChevronRight,
  Check,
  CircleAlert,
  CircleCheckBig,
  Inbox,
  LockKeyhole,
  MailCheck,
  RotateCw,
  Search,
  SquareCheckBig,
} from '@vben/icons';
import {
  Alert,
  Button,
  Checkbox,
  DatePicker,
  Drawer,
  Empty,
  Input,
  Modal,
  Select,
  Tabs,
  TabPane,
  Tag,
  message,
} from 'ant-design-vue';
import type { Notice } from '#/api/core/notifications';
import {
  categories,
  getNotifications,
  markRead,
  noticeTime,
  readVersion,
  relatedPage,
  unreadCount,
} from '#/api/core/notifications';
import StaffPage from '#/components/staff-page.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { useCatalogLoad, useTableSearch } from '../catalog/catalog-state';
import CatalogPagination from '../catalog/catalog-pagination.vue';

const { RangePicker } = DatePicker;
const compact = useMediaQuery('(max-width: 800px)');
const router = useRouter();
const { allowsPage } = useStaffPermissions();
const category = ref<keyof typeof categories>('all');
const status = ref<'all' | 'unread' | 'read'>('all');
const range = ref<[string, string]>();
const input = ref('');
const keyword = ref('');
const page = ref(1);
const size = ref(10);
const selected = ref<string[]>([]);
const detail = ref<Notice>();
const saving = ref(false);
const icons = {
  alert: CircleAlert,
  recovery: CircleCheckBig,
  review: Inbox,
  business: SquareCheckBig,
  security: LockKeyhole,
};
const tabItems = Object.entries(categories).map(([key, label]) => ({
  key,
  label,
}));
const search = useTableSearch(() => {
  keyword.value = input.value.trim();
});
const filters = computed(() => ({
  category: category.value,
  read_state: status.value,
  q: keyword.value || undefined,
  start_date: range.value?.[0],
  end_date: range.value?.[1],
}));
watch(filters, () => {
  page.value = 1;
});
const params = computed(() => ({
  ...filters.value,
  page: page.value,
  page_size: size.value,
}));
const { data, loading, error, reload } = useCatalogLoad(
  params,
  getNotifications,
);
const unread = computed(
  () => data.value?.items.filter((n) => !n.seen).map((n) => n.id) ?? [],
);
const related = computed(() => detail.value && relatedPage(detail.value, allowsPage));
watch([readVersion, unreadCount], reload);
watch(data, (feed) => {
  selected.value = selected.value.filter((id) => unread.value.includes(id));
  if (!feed) return;
  const last = Math.max(1, Math.ceil(feed.total / size.value));
  if (page.value > last) page.value = last;
  const visible = feed.items.find((n) => n.id === detail.value?.id);
  if (visible) detail.value = visible;
});
function changePage(next: number, count: number) {
  page.value = size.value === count ? next : 1;
  size.value = count;
}
function reset() {
  input.value = '';
  search.apply();
  range.value = undefined;
  status.value = 'all';
  category.value = 'all';
  page.value = 1;
}
async function read(ids: string[] | 'all') {
  if (saving.value) return;
  saving.value = true;
  try {
    await markRead(ids);
    if (detail.value && (ids === 'all' || ids.includes(detail.value.id)))
      detail.value = { ...detail.value, seen: true };
    selected.value = [];
    if (ids === 'all' || ids.length > 1) message.success('已标为已读');
  } finally {
    saving.value = false;
  }
}
function readAll() {
  Modal.confirm({
    title: '将所有未读消息标为已读？',
    content: '本操作包含其他分类及当前筛选范围外的消息。',
    okText: '全部已读',
    cancelText: '取消',
    onOk: () => read('all'),
  });
}
async function view(item: Notice) {
  detail.value = item;
  if (!item.seen) await read([item.id]);
}
function go() {
  if (!related.value) return;
  const path = related.value.path;
  detail.value = undefined;
  router.push(path);
}
function check(id: string, checked: boolean) {
  selected.value = checked
    ? [...selected.value, id]
    : selected.value.filter((v) => v !== id);
}
</script>
<template>
  <StaffPage wide>
    <div class="inbox">
      <header>
        <div class="heading">
          <h2>消息中心</h2>
          <span>{{ unreadCount }} 条未读</span>
        </div>
        <div class="actions">
          <Button
            :disabled="!selected.length || saving"
            @click="read(selected)"
          >
            <template #icon><Check class="size-4" /></template>标记已读{{
              selected.length ? ' (' + selected.length + ')' : ''
            }}
          </Button>
          <Button
            type="primary"
            :disabled="!unreadCount || saving"
            @click="readAll"
          >
            <template #icon><MailCheck class="size-4" /></template>全部已读
          </Button>
        </div>
      </header>
      <div class="content">
        <Tabs v-model:active-key="category"
          ><TabPane v-for="tab in tabItems" :key="tab.key" :tab="tab.label"
        /></Tabs>
        <div class="filters">
          <Input
            v-model:value="input"
            placeholder="搜索消息标题或内容"
            aria-label="搜索消息标题或内容"
            :maxlength="100"
            allow-clear
            @update:value="() => search.schedule()"
            @press-enter="search.apply"
          >
            <template #prefix
              ><Search class="size-4 text-muted-foreground"
            /></template>
          </Input>
          <Select
            v-model:value="status"
            aria-label="阅读状态"
            :options="[
              { label: '全部状态', value: 'all' },
              { label: '未读', value: 'unread' },
              { label: '已读', value: 'read' },
            ]"
          />
          <RangePicker
            v-model:value="range"
            value-format="YYYY-MM-DD"
            :placeholder="['开始日期', '结束日期']"
          />
          <div class="actions">
            <Button @click="reset">重置</Button>
            <Button
              title="刷新消息"
              aria-label="刷新消息"
              :loading="loading"
              @click="reload"
              ><template #icon><RotateCw class="size-4" /></template
            ></Button>
          </div>
        </div>
        <Alert v-if="error" show-icon type="error" :message="error" />
        <div class="list" :aria-busy="loading">
          <div class="line headings">
            <Checkbox
              aria-label="选择本页未读消息"
              :disabled="!unread.length || saving"
              :checked="!!unread.length && selected.length === unread.length"
              :indeterminate="
                !!selected.length && selected.length < unread.length
              "
              @change="selected = $event.target.checked ? [...unread] : []"
            />
            <span>{{ compact ? '本页未读' : '消息标题与摘要' }}</span>
            <span v-if="!compact">消息分类</span>
            <span v-if="!compact">接收范围</span>
            <span v-if="!compact">阅读状态</span>
            <span v-if="!compact">接收时间（北京时间）</span>
            <span v-if="!compact">操作</span>
          </div>
          <Empty
            v-if="!data?.items.length && !error"
            class="my-12"
            :description="
              loading
                ? '正在加载消息…'
                : keyword || range || category !== 'all' || status !== 'all'
                  ? '没有符合条件的消息'
                  : '暂无消息'
            "
          />
          <article
            v-for="item in data?.items"
            :key="item.id"
            class="line"
            :class="{ fresh: !item.seen }"
          >
            <Checkbox
              :aria-label="'选择 ' + item.title"
              :checked="selected.includes(item.id)"
              :disabled="item.seen || saving"
              @change="check(item.id, !!$event.target.checked)"
            />
            <button class="summary" :disabled="saving" @click="view(item)">
              <span class="symbol" :class="item.category"
                ><component :is="icons[item.category]" class="size-5"
              /></span>
              <span class="copy">
                <strong>{{ item.title }}</strong>
                <span>{{ item.body }}</span>
              </span>
            </button>
            <div class="category">
              <span>{{ categories[item.category] }}</span>
              <span v-if="item.incident_status" :class="item.incident_status">{{
                item.incident_status === 'active' ? '异常中' : '已恢复'
              }}</span>
            </div>
            <span v-if="!compact">{{
              item.recipient_scope === 'admin' ? '管理员' : '仅本人'
            }}</span>
            <span class="state">{{ item.seen ? '已读' : '未读' }}</span>
            <time>{{ noticeTime(item.created_at) }}</time>
            <div class="operations">
              <Button
                type="link"
                size="small"
                :disabled="saving"
                @click="view(item)"
                >详情</Button
              >
              <Button
                v-if="!item.seen"
                type="link"
                size="small"
                :disabled="saving"
                @click="read([item.id])"
                >标为已读</Button
              >
            </div>
          </article>
          <CatalogPagination
            :current="page"
            :page-size="size"
            :total="data?.total ?? 0"
            @change="changePage"
          />
        </div>
      </div>
    </div>
    <Drawer
      :open="!!detail"
      width="min(100vw, 520px)"
      title="消息详情"
      @close="detail = undefined"
    >
      <template v-if="detail">
        <div class="detail-title">
          <span class="symbol" :class="detail.category"
            ><component :is="icons[detail.category]" class="size-5"
          /></span>
          <h3>{{ detail.title }}</h3>
        </div>
        <dl>
          <dt>消息分类</dt>
          <dd>{{ categories[detail.category] }}</dd>
          <dt>接收时间</dt>
          <dd>{{ noticeTime(detail.created_at) }}（北京时间）</dd>
          <dt>接收范围</dt>
          <dd>
            {{ detail.recipient_scope === 'admin' ? '管理员' : '仅本人' }}
          </dd>
          <dt>阅读状态</dt>
          <dd>{{ detail.seen ? '已读' : '未读' }}</dd>
          <template v-if="detail.incident_status">
            <dt>故障状态</dt>
            <dd>
              <Tag
                :color="
                  detail.incident_status === 'active' ? 'error' : 'success'
                "
                >{{
                  detail.incident_status === 'active' ? '异常中' : '已恢复'
                }}</Tag
              >
            </dd>
          </template>
          <dt>消息编号</dt>
          <dd>{{ detail.id }}</dd>
        </dl>
        <strong>消息内容</strong>
        <p>{{ detail.body }}</p>
      </template>
      <template #footer>
        <div class="actions justify-end">
          <Button @click="detail = undefined">关闭</Button>
          <Button v-if="related" type="primary" @click="go"
            >{{ related.label }}<ChevronRight class="ml-1 size-4"
          /></Button>
        </div>
      </template>
    </Drawer>
  </StaffPage>
</template>
<style scoped>
.inbox {
  --line: hsl(var(--border));
  --secondary: hsl(var(--muted-foreground));
  --blue: hsl(var(--primary));
  border: 1px solid var(--line);
  border-radius: 8px;
  background: hsl(var(--card));
}
header,
.heading,
.actions,
.detail-title,
.summary {
  display: flex;
  align-items: center;
  gap: 12px;
}
header {
  padding: 22px 26px;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  flex-wrap: wrap;
}
h2,
h3 {
  font-size: 18px;
  font-weight: 600;
}
.heading span {
  color: var(--blue);
  font-size: 13px;
}
.actions {
  gap: 8px;
}
.content {
  padding: 4px 26px 24px;
}
.filters {
  display: grid;
  grid-template-columns: minmax(180px, 340px) 126px minmax(240px, 300px) auto;
  gap: 12px;
  margin: 4px 0 20px;
}
.list {
  overflow: hidden;
  border-radius: 7px;
  border: 1px solid var(--line);
}
.line {
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr) 100px 88px 78px 175px 116px;
  gap: 12px;
  align-items: center;
  padding: 16px 20px;
}
.headings {
  font-weight: 600;
  background: hsl(var(--muted) / 60%);
  padding-block: 13px;
}
article {
  border-top: 1px solid var(--line);
}
article.fresh {
  background: color-mix(in srgb, var(--blue) 3%, transparent);
}
article:hover {
  background: hsl(var(--muted) / 50%);
}
.summary {
  min-width: 0;
  text-align: left;
}
.symbol {
  display: grid;
  place-items: center;
  flex: none;
  width: 38px;
  height: 38px;
  border-radius: 8px;
  color: hsl(var(--primary));
  background: color-mix(in srgb, currentColor 9%, transparent);
}
.alert,
.active {
  color: #d44242;
}
.recovery,
.recovered {
  color: #079576;
}
.business {
  color: #087caa;
}
.security {
  color: #b67611;
}
.copy {
  display: grid;
  min-width: 0;
  gap: 4px;
}
.copy > * {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.copy strong {
  font-weight: 500;
  font-size: 15px;
}
.fresh strong {
  font-weight: 600;
}
.summary:hover strong,
.fresh .state {
  color: var(--blue);
}
.state:before {
  display: inline-block;
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  margin-right: 6px;
  background: currentColor;
  vertical-align: middle;
}
.state,
time,
.copy span,
dt {
  color: hsl(var(--muted-foreground));
  font-size: 13px;
}
time {
  font-variant-numeric: tabular-nums;
}
.category {
  display: grid;
  gap: 3px;
}
.category span + span {
  font-size: 12px;
}
.operations {
  display: flex;
  gap: 2px;
}
.detail-title {
  align-items: start;
}
h3 {
  overflow-wrap: anywhere;
  line-height: 1.6;
}
dl {
  display: grid;
  grid-template-columns: 82px minmax(0, 1fr);
  gap: 16px 12px;
  padding: 22px 0;
  border-bottom: 1px solid hsl(var(--border));
  margin: 0 0 22px;
}
dd,
p {
  overflow-wrap: anywhere;
  margin: 0;
}
p {
  white-space: pre-wrap;
  line-height: 1.8;
  margin-top: 12px;
}
@media (max-width: 1439px) {
  .line {
    grid-template-columns: 18px minmax(0, 1fr) 78px 66px 68px 142px 115px;
    gap: 8px;
    padding-inline: 13px;
  }
  .content {
    padding-inline: 18px;
  }
}
@media (max-width: 1160px) {
  .line {
    grid-template-columns: 18px minmax(0, 1fr) 75px 75px 139px 108px;
  }
  .line > :nth-child(4) {
    display: none;
  }
  .filters {
    grid-template-columns: 1fr 140px;
  }
}
@media (max-width: 800px) {
  header,
  .content {
    padding: 16px;
  }
  .content {
    padding-top: 0;
  }
  .filters {
    grid-template-columns: minmax(0, 1fr) 115px;
    gap: 10px;
  }
  .line {
    grid-template-columns: 18px minmax(0, 1fr) auto;
    gap: 10px;
  }
  .line > :nth-child(4) {
    display: block;
  }
  .summary {
    grid-column: 2/-1;
  }
  .category {
    grid-column: 2;
    display: flex;
    gap: 8px;
    font-size: 13px;
  }
  time {
    grid-column: 2/-1;
  }
  .operations {
    grid-column: 2/-1;
  }
  .headings span {
    grid-column: 2/-1;
  }
}
@media (max-width: 540px) {
  .filters {
    grid-template-columns: minmax(0, 1fr);
  }
  .summary .symbol {
    display: none;
  }
  .line {
    padding: 12px 10px;
  }
  .copy strong {
    font-size: 14px;
  }
}
</style>
