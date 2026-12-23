<script setup lang="ts">
import type { Settings } from '#/api/core/platform';
import { computed, onActivated, onMounted, ref, watch } from 'vue';
import { onBeforeRouteLeave, useRoute } from 'vue-router';
import {
  Eye,
  Inbox,
  History,
  MessageSquareCode,
  LayoutGrid,
  LockKeyhole,
  Monitor,
  RotateCw,
  Save,
  Upload as UploadIcon,
  UserRoundPen,
} from '@vben/icons';
import {
  Alert,
  Button,
  Input,
  InputNumber,
  InputPassword,
  Modal,
  Progress,
  Select,
  Skeleton,
  Switch,
  Upload,
  message,
} from 'ant-design-vue';
import { analyticsApi } from '#/api/core/analytics';
import {
  checkService,
  defaults,
  getSettings,
  memberInvitationsEnabled,
  platform,
  saveSettings,
} from '#/api/core/platform';
import { getApiMessage } from '#/api/request';
import StaffPage from '#/components/staff-page.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import BackupHistory from './backup-history.vue';
import MessageChannels from './message-channels.vue';
import SettingsDialog from '../analytics/settings-dialog.vue';
import {
  collectionStatus,
  statisticsTime,
} from '../analytics/statistics-format';
import { formatSize } from '../files/file-display';
import PlatformMark from '#/components/platform-mark.vue';
import { displayTime, useCatalogLoad } from '../catalog/catalog-state';

const checking = ref('');
const inviteDurations = [
  ...Array.from({ length: 7 }, (_, i) => ({
    value: (i + 1) * 24,
    label: i + 1 + ' 天',
  })),
  ...Array.from({ length: 168 }, (_, i) => ({
    value: i + 1,
    label: i + 1 + ' 小时',
  })).filter((option) => option.value % 24),
];
async function probe(service: string) {
  if (checking.value) return;
  checking.value = service;
  try {
    message.success((await checkService(service)).result, 6);
  } finally {
    checking.value = '';
  }
}
const nav = [
  ['基础设置', LayoutGrid],
  [memberInvitationsEnabled ? '注册与邀请' : '注册设置', UserRoundPen],
  ['登录与安全', LockKeyhole],
  ['第三方服务', Inbox],
  ['系统状态', Monitor],
  ['数据备份', History],
  ['第三方消息发送', MessageSquareCode],
  ['访问统计', Eye],
] as const;
const images = [
  ['logo', '平台 Logo'],
  ['favicon', '标签页图标'],
  ['login_logo', '登录页 Logo'],
  ['background', '登录页背景'],
] as const;
const active = ref(0);
const route = useRoute();
function openSection() {
  if (route.path !== '/manage/settings') return;
  if (route.query.section === 'backups') active.value = 5;
  if (route.query.section === 'channels') active.value = 6;
  if (route.query.section === 'analytics') active.value = 7;
}
watch(() => route.fullPath, openSection, { immediate: true });
onActivated(openSection);
const data = ref<Settings>();
const original = ref<Settings>();
const password = ref('');
const confirm = ref(false);
const busy = ref(false);
const error = ref('');
const draft = computed(() => data.value?.appearance);
const rules = computed(() => data.value?.policy);
const { allowsPage, superAdministrator } = useStaffPermissions();
const restrictedRegistration = computed(
  () => !superAdministrator.value && rules.value?.registration_role === 'admin',
);
const deadlinePassed = ref(false);
watch(
  () => rules.value?.until,
  (value, _, onCleanup) => {
    let timer: ReturnType<typeof setTimeout>;
    const checkDeadline = () => {
      const remaining = value ? Date.parse(value) - Date.now() : Infinity;
      deadlinePassed.value = !(remaining > 0);
      if (value && remaining > 0) {
        timer = setTimeout(checkDeadline, Math.min(remaining, 2_147_483_647));
      }
    };
    checkDeadline();
    onCleanup(() => clearTimeout(timer));
  },
);
const registrationOpen = computed({
  get: () => !!rules.value?.registration && !deadlinePassed.value,
  set(enabled: boolean) {
    const policy = rules.value;
    if (!policy || (enabled && restrictedRegistration.value)) return;
    if (enabled && deadlinePassed.value) {
      Modal.confirm({
        title: '重新开放自主注册？',
        content: '原截止时间已过。继续后可设置新的截止时间，留空并保存将长期开放注册。',
        okText: '继续设置',
        cancelText: '取消',
        onOk() {
          policy.until = null;
          policy.registration = true;
        },
      });
      return;
    }
    policy.registration = enabled;
  },
});
const status = computed(() => data.value?.status);
const showPolicy = ref(false);
const {
  data: visits,
  error: visitsError,
  loading: visitsLoading,
  reload: reloadVisits,
} = useCatalogLoad(
  computed(() =>
    active.value === 7 && route.name === 'PlatformSettings'
      ? data.value
      : undefined,
  ),
  (_settings, signal) => analyticsApi.settings(signal),
);

watch(visits, (value, _, onCleanup) => {
  if (!value || active.value !== 7) return;
  const delay = value.ready && value.enabled !== value.collecting ? 3000 : 30000;
  const timer = setTimeout(reloadVisits, delay);
  onCleanup(() => clearTimeout(timer));
});
async function toggleCollection() {
  if (!visits.value?.can_edit || busy.value || visitsLoading.value) return;
  busy.value = true;
  visitsError.value = '';
  try {
    visits.value = await analyticsApi.updateCollection(!visits.value.enabled);
    message.success(
      visits.value.enabled ? '已提交开启请求' : '已提交暂停请求',
    );
  } catch (error_) {
    visitsError.value = getApiMessage(error_, '更新访问统计开关失败');
  } finally {
    busy.value = false;
  }
}

const gb = 1024 ** 3;
const capacityLimit = computed(() =>
  rules.value?.file_capacity_gb ?? (status.value?.capacity ?? 0) / gb,
);
function changeLimit(value: number | string | null) {
  if (rules.value && typeof value === 'number' && value > 0)
    rules.value.file_capacity_gb = value;
}
function toggleLimit() {
  if (!rules.value || !status.value) return;
  rules.value.file_capacity_gb = capacityLimit.value
    ? 0
    : Math.max(100, Math.ceil(status.value.used / gb));
}
const sensitive = computed(
  () => JSON.stringify(rules.value) !== JSON.stringify(original.value?.policy),
);
const dirty = computed(
  () =>
    sensitive.value ||
    JSON.stringify(draft.value) !== JSON.stringify(original.value?.appearance),
);
function reset() {
  if (original.value) data.value = JSON.parse(JSON.stringify(original.value));
  error.value = '';
}
function apply(info: Settings) {
  original.value = info;
  reset();
  platform.value = {
    appearance: info.appearance,
    registration:
      info.policy.registration &&
      (!info.policy.until || Date.parse(info.policy.until) > Date.now()),
    password_length: info.policy.password_length,
  };
}
async function refresh() {
  busy.value = true;
  try {
    apply(await getSettings());
  } catch (e) {
    error.value = getApiMessage(e, '读取系统设置失败');
  } finally {
    busy.value = false;
  }
}
onMounted(refresh);
onBeforeRouteLeave(
  () =>
    !busy.value &&
    (!dirty.value || window.confirm('还有未保存的系统设置，确定离开吗？')),
);
async function submit() {
  if (!data.value || !dirty.value || busy.value) return;
  if (!draft.value?.name.trim()) {
    active.value = 0;
    message.warning('请填写平台名称');
    return;
  }
  if (sensitive.value && !confirm.value) {
    password.value = '';
    confirm.value = true;
    return;
  }
  if (confirm.value && !password.value) return;
  busy.value = true;
  try {
    apply(await saveSettings(data.value, password.value || undefined));
    confirm.value = false;
    message.success('系统设置已保存');
  } catch (e) {
    error.value = getApiMessage(e, '保存失败，请检查输入内容');
    confirm.value = false;
  } finally {
    password.value = '';
    busy.value = false;
  }
}
function upload(key: (typeof images)[number][0], file: File) {
  if (
    !['image/jpeg', 'image/png', 'image/webp'].includes(file.type) ||
    file.size > 3145728
  ) {
    message.error('请选择 3 MB 以内的 JPG、PNG 或 WebP 图片');
    return false;
  }
  const reader = new FileReader();
  reader.onload = () => {
    if (draft.value) draft.value[key] = String(reader.result);
  };
  reader.readAsDataURL(file);
  return false;
}
const until = computed({
  get() {
    const value = rules.value?.until;
    if (!value) return '';
    const time = new Date(value);
    return new Date(time.getTime() - time.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 16);
  },
  set(value: string) {
    if (rules.value)
      rules.value.until = value ? new Date(value).toISOString() : null;
  },
});
function size(bytes: number) {
  return bytes >= 1073741824
    ? (bytes / 1073741824).toFixed(1) + ' GB'
    : (bytes / 1048576).toFixed(1) + ' MB';
}
</script>
<template>
  <StaffPage wide>
    <header class="flex flex-wrap items-center justify-between gap-3 mb-5">
      <h1 class="text-2xl font-semibold">系统设置</h1>
      <div class="flex items-center gap-2">
        <template v-if="dirty">
          <Button :disabled="busy" @click="reset"
            ><template #icon><RotateCw class="size-4" /></template
            >放弃修改</Button
          >
          <Button type="primary" :loading="busy" @click="submit"
            ><template #icon><Save class="size-4" /></template>保存设置</Button
          >
        </template>
        <Button v-else :loading="busy" @click="refresh"
          ><template #icon><RotateCw class="size-4" /></template>刷新</Button
        >
      </div>
    </header>
    <Alert v-if="error" type="error" show-icon class="mb-4" :message="error" />
    <Skeleton v-if="!data && busy" active />
    <div v-if="data && draft && rules && status" class="workspace">
      <Select
        v-model:value="active"
        class="mobile-nav"
        aria-label="设置分类"
        size="large"
        :options="nav.map(([label], value) => ({ label, value }))"
      />
      <nav aria-label="设置分类">
        <button
          v-for="([title, icon], idx) in nav"
          :key="title"
          :aria-current="idx === active ? 'page' : undefined"
          @click="active = idx"
        >
          <component :is="icon" class="size-4" />{{ title }}
        </button>
      </nav>
      <main>
        <div class="heading">
          <h2>{{ nav[active]?.[0] }}</h2>
          <small v-if="active < 5">{{
            dirty
              ? '有未保存的修改'
              : '上次更新 ' + displayTime(data.updated_at)
          }}</small>
        </div>
        <div v-if="active === 0" class="appearance">
          <section>
            <label
              >平台名称<Input
                v-model:value="draft.name"
                :maxlength="32"
                show-count
            /></label>
            <label
              >浏览器标签页标题<Input
                v-model:value="draft.title"
                :placeholder="draft.name"
                :maxlength="48"
            /></label>
            <label
              >登录页版权信息<Input
                v-model:value="draft.copyright"
                placeholder="选填"
                :maxlength="100"
            /></label>
            <div v-for="[key, label] in images" :key="key" class="asset">
              <PlatformMark
                v-if="key !== 'background'"
                :src="draft[key] || (key === 'login_logo' ? draft.logo : '')"
              />
              <img
                v-else-if="draft[key]"
                class="size-[34px] object-cover rounded"
                :src="draft[key]"
                alt="背景"
              />
              <Monitor v-else class="size-[34px] p-1 text-muted-foreground" />
              <span class="flex flex-1 flex-wrap items-center gap-x-3">
                <span>{{ label }}</span>
                <small v-if="key !== 'background'">推荐使用透明底图的 logo</small>
              </span>
              <Button
                v-if="draft[key]"
                type="text"
                :aria-label="'重置' + label"
                @click="draft[key] = ''"
                ><RotateCw class="size-4"
              /></Button>
              <Upload
                :show-upload-list="false"
                accept="image/png,image/jpeg,image/webp"
                :before-upload="(file: File) => upload(key, file)"
              >
                <Button
                  ><template #icon><UploadIcon class="size-4" /></template
                  >{{ draft[key] ? '更换' : '上传' }}</Button
                >
              </Upload>
            </div>
            <small>JPG、PNG、WebP · 单张最大 3 MB</small>
          </section>
          <aside>
            <div class="flex justify-between items-center mb-3">
              <strong>实时预览</strong
              ><Button
                type="link"
                size="small"
                @click="Object.assign(draft, defaults)"
                ><template #icon><RotateCw class="size-4" /></template
                >恢复默认</Button
              >
            </div>
            <div class="preview">
              <div class="browser">
                <span>● ● ●</span>
                <div>
                  <img
                    v-if="draft.favicon"
                    :src="draft.favicon"
                    class="size-4"
                    alt=""
                  /><Monitor v-else class="size-3" /><span class="truncate"
                    >工作台 · {{ draft.title || draft.name }}</span
                  >
                </div>
              </div>
              <div class="screen">
                <div class="rail">
                  <div class="flex gap-2 items-center">
                    <PlatformMark :src="draft.logo" /><b>{{ draft.name }}</b>
                  </div>
                  <div class="selected">
                    <LayoutGrid class="size-3" />工作台
                  </div>
                  <div class="line"></div>
                  <div class="line"></div>
                </div>
                <div class="mini">
                  <b>工作台</b>
                  <div v-for="n in 4" :key="n"></div>
                </div>
              </div>
            </div>
            <div
              class="login-preview"
              :style="{
                backgroundImage: draft.background
                  ? 'url(' + draft.background + ')'
                  : undefined,
              }"
            >
              <div class="flex items-center gap-2">
                <PlatformMark :src="draft.login_logo || draft.logo" /><strong>{{
                  draft.name
                }}</strong>
              </div>
              <span>{{ draft.copyright || '登录页' }}</span>
            </div>
          </aside>
        </div>
        <section v-else-if="active === 1">
          <div class="row">
            <div>
              <b>开放自主注册</b>
              <p>邮箱验证成功后自动登录。留空域名将允许任意邮箱注册。</p>
            </div>
            <Switch
              v-model:checked="registrationOpen"
              :disabled="restrictedRegistration && !registrationOpen"
              aria-label="开放自主注册"
            />
          </div>
          <Alert
            v-if="rules.registration && deadlinePassed && rules.until"
            class="registration-alert"
            type="info"
            show-icon
            :message="`已于 ${displayTime(rules.until)} 到期，自主注册已关闭。`"
          />
          <div class="row">
            <div>
              <b>新注册用户角色</b>
              <p v-if="restrictedRegistration">仅总管理员可开放或修改管理员注册。普通管理员可关闭注册。</p>
              <p v-else-if="!superAdministrator">仅总管理员可修改新注册用户角色。</p>
            </div>
            <Select
              v-model:value="rules.registration_role"
              :disabled="!superAdministrator"
              aria-label="新注册用户角色"
              style="width: 160px"
              :options="[
                { value: 'editor', label: '维护专员' },
                { value: 'admin', label: '管理员' },
              ]"
            />
          </div>
          <Alert
            v-if="registrationOpen && rules.registration_role === 'admin'"
            class="registration-alert"
            type="warning"
            show-icon
            message="开放注册后，所有符合条件的自主注册用户都会获得管理员权限，包括成员管理和系统设置权限。"
          />
          <template v-if="registrationOpen">
            <label
              >开放截止时间 · 留空长期开放<Input
                v-model:value="until"
                :disabled="restrictedRegistration"
                type="datetime-local"
            /></label>
            <label
              >允许注册的邮箱域名<Select
                v-model:value="rules.domains"
                :disabled="restrictedRegistration"
                mode="tags"
                :token-separators="[',', ' ', '，']"
                placeholder="不限域名"
            /></label>
          </template>
          <div v-if="memberInvitationsEnabled && allowsPage('page.members')" class="row">
            <div>
              <b>允许邀请注册</b>
              <p>每条邀请限用一次，关闭后未使用的邀请将作废。</p>
            </div>
            <Switch
              v-model:checked="rules.invitations"
              aria-label="允许邀请注册"
            />
          </div>
          <div v-if="memberInvitationsEnabled && rules.invitations" class="row">
            <span>邀请链接默认有效期</span>
            <Select
              v-model:value="rules.invite_hours"
              aria-label="邀请链接默认有效期"
              style="width: 160px"
              :options="inviteDurations"
              show-search
              option-filter-prop="label"
            />
          </div>
          <div v-if="memberInvitationsEnabled" class="row">
            <span>待使用邀请 · {{ status.pending }} 条</span
            ><RouterLink to="/manage/team/members">成员角色管理 →</RouterLink>
          </div>
        </section>
        <section v-else-if="active === 2">
          <div class="row">
            <b>当前登录方式</b
            ><span>{{
              status.email_login ? '邮箱验证码或密码' : '用户名或邮箱加密码'
            }}</span>
          </div>
          <div class="row">
            <div>
              <b>允许多设备同时登录</b>
              <p>关闭后，下次登录将退出该账号的其他会话。</p>
            </div>
            <Switch
              v-model:checked="rules.concurrent"
              aria-label="允许多设备同时登录"
            />
          </div>
          <div class="row">
            <b>新会话有效期</b
            ><InputNumber
              v-model:value="rules.session_days"
              :min="1"
              :max="30"
              aria-label="新会话有效期"
              addon-after="天"
            />
          </div>
          <div class="row">
            <b>新密码最小长度</b
            ><InputNumber
              v-model:value="rules.password_length"
              :min="12"
              :max="30"
              aria-label="新密码最小长度"
              addon-after="位"
            />
          </div>
          <div class="row">
            <b>每个账号每分钟最多登录尝试</b
            ><InputNumber
              v-model:value="rules.attempts"
              :min="3"
              :max="10"
              aria-label="登录尝试"
              addon-after="次"
            />
          </div>
          <div class="row">
            <b>修改密码后退出所有会话</b><span>始终开启</span>
          </div>
        </section>
        <section v-else-if="active === 3">
          <h3 class="flex justify-between items-center">
            腾讯云邮件推送<Button
              :loading="checking === 'mail'"
              :disabled="!status.sender"
              @click="probe('mail')"
              ><template #icon><Inbox class="size-4" /></template
              >发测试邮件给我</Button
            >
          </h3>
          <div class="row">
            发件邮箱<span>{{ status.sender || '未配置' }}</span>
          </div>
          <div class="row">
            验证码模板<span>{{ status.template }} · {{ draft.name }}</span>
          </div>
          <h3 class="flex justify-between items-center">
            阿里云机器翻译<Button
              :loading="checking === 'translation'"
              :disabled="!status.region"
              @click="probe('translation')"
              ><template #icon><RotateCw class="size-4" /></template
              >测试翻译</Button
            >
          </h3>
          <div class="row">
            服务地域<span>{{ status.region || '未配置' }}</span>
          </div>
          <h3 class="flex justify-between items-center">
            文件存储<Button
              v-if="status.bucket"
              :loading="checking === 'cos'"
              @click="probe('cos')"
              ><template #icon><RotateCw class="size-4" /></template>核验
              COS</Button
            >
          </h3>
          <div class="row">
            存储位置<span>{{
              status.bucket
                ? status.bucket + ' · ' + status.cos_region
                : '本地存储'
            }}</span>
          </div>
          <div class="row">
            单文件上限 / 回收站保留<span
              >{{ size(status.file_max) }} / {{ status.retention }} 天</span
            >
          </div>
          <div class="row">单批次附件上限<span>{{ size(status.batch_max) }}</span></div>
          <h3>文件库容量</h3>
          <div class="row">
            <div>
              <b>限制文件库总容量</b>
              <p>每增长 100 GB 通知一次</p>
            </div>
            <Switch aria-label="限制文件库总容量" :checked="capacityLimit > 0" @change="toggleLimit" />
          </div>
          <div v-if="capacityLimit > 0" class="row">
            <span>容量上限</span>
            <InputNumber
              aria-label="容量上限"
              :value="capacityLimit"
              :min="1"
              :max="8000000"
              :precision="0"
              addon-after="GB"
              style="width: 190px"
              @change="changeLimit"
            />
          </div>
          <div class="row">
            <b>已使用 {{ formatSize(status.used) }}</b>
            <span>{{ capacityLimit ? capacityLimit + ' GB' : '不限制' }}</span>
          </div>
          <Progress
            v-if="capacityLimit > 0"
            :percent="
              Math.min(100, Math.round((status.used / (capacityLimit * gb)) * 100))
            "
          />
        </section>
        <BackupHistory v-else-if="active === 5" :key="data.updated_at" />
        <section v-else-if="active === 6"><MessageChannels /></section>
        <section v-else-if="active === 7">
          <Alert
            v-if="visitsError"
            :message="visitsError"
            type="error"
            show-icon
          />
          <Skeleton v-if="visitsLoading && !visits" active />
          <template v-if="visits">
            <div class="row">
              <div>
                <b>启用访问统计</b>
                <p>
                  对所有品牌生效。关闭后停止采集新访问，历史统计按保留期限清理。
                </p>
              </div>
              <Switch
                aria-label="启用访问统计"
                :checked="visits.ready && visits.enabled"
                :disabled="!visits.can_edit || !visits.ready || busy || visitsLoading"
                @change="toggleCollection"
              />
            </div>
            <div class="row">
              <b>采集状态</b>
              <span :class="{ 'text-emerald-600': visits.collecting }">
                {{ $t('analytics.' + collectionStatus(visits)) }}
              </span>
            </div>
            <div class="row">
              采集环境
              <span>{{
                visits.ready ? '已就绪' : '未就绪，请联系运维人员检查配置'
              }}</span>
            </div>
            <div class="row">
              国家或地区离线库
              <span>{{
                visits.geo_ready ? '已加载' : '未加载，地区显示为未知'
              }}</span>
            </div>
            <div class="row">
              采集启用时间（北京时间）
              <span>{{ statisticsTime(visits.enabled_at) || '尚未开始' }}</span>
            </div>
            <div class="row">
              最新统计时间（北京时间）
              <span>{{
                statisticsTime(visits.processed_through_at) || '暂无统计'
              }}</span>
            </div>
            <div class="row">
              保留期限
              <div class="flex flex-wrap items-center gap-3">
                <span>{{ visits.retention_days }} 天</span>
                <Button
                  :disabled="busy || visitsLoading"
                  @click="showPolicy = true"
                >
                  统计口径与保留设置
                </Button>
              </div>
            </div>
            <SettingsDialog v-model:open="showPolicy" @saved="reloadVisits" />
          </template>
        </section>
        <section v-else>
          <div class="row">
            <b>应用接口与数据库</b
            ><span class="text-emerald-600">连接正常</span>
          </div>
          <div class="row">
            数据库版本<span>{{ status.migration }}</span>
          </div>
          <div class="row">
            已启用账号<span>{{ status.users }}</span>
          </div>
          <div class="row">
            有效会话<span>{{ status.sessions }}</span>
          </div>
          <div class="row">
            排队及运行中的后台任务<span>{{ status.jobs }}</span>
          </div>
          <div class="row">
            失败任务总数<span>{{ status.failed }}</span>
          </div>
        </section>
      </main>
    </div>
    <Modal
      v-model:open="confirm"
      centered
      title="确认修改系统策略"
      ok-text="确认保存"
      cancel-text="取消"
      :confirm-loading="busy"
      @ok="submit"
      @cancel="password = ''"
    >
      <label
        >管理员当前密码<InputPassword
          v-model:value="password"
          autocomplete="current-password"
          @press-enter="submit"
      /></label>
    </Modal>
  </StaffPage>
</template>
<style scoped>
.workspace {
  --rule: hsl(var(--border));
  --soft: hsl(var(--muted));
  --ink: hsl(var(--primary));
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  align-items: start;
  gap: 24px;
}
nav,
main {
  background: hsl(var(--card));
  border: 1px solid var(--rule);
  border-radius: 8px;
  min-width: 0;
}
nav {
  display: grid;
  gap: 4px;
  padding: 8px;
}
nav button,
.asset,
.selected,
.browser,
.browser div,
.heading,
.row {
  display: flex;
  align-items: center;
  gap: 12px;
}
nav button {
  padding: 13px 15px;
  border-radius: 6px;
  white-space: nowrap;
  transition: background 0.15s;
}
nav button:hover {
  background: var(--soft);
}
nav button[aria-current] {
  background: color-mix(in srgb, var(--ink) 10%, transparent);
  color: var(--ink);
  font-weight: 600;
}
.heading,
.row {
  justify-content: space-between;
  flex-wrap: wrap;
}
.heading {
  border-bottom: 1px solid var(--rule);
  padding: 20px 28px;
}
h2 {
  font-size: 18px;
  font-weight: 600;
}
h3 {
  color: var(--ink);
  font-weight: 600;
  padding: 12px 0 4px;
}
.appearance {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(300px, 1fr);
}
section,
aside {
  min-width: 0;
  padding: 24px 28px;
}
label {
  display: grid;
  gap: 8px;
  margin: 0 0 18px;
  font-weight: 500;
}
.asset {
  padding-block: 13px;
  border-top: 1px solid var(--rule);
}
.row {
  min-height: 66px;
  padding: 16px 0;
  border-bottom: 1px solid var(--rule);
  overflow-wrap: anywhere;
}
.row:last-child {
  border: none;
}
.row > div:first-child:not(:only-child) {
  flex: 1;
}
.workspace .registration-alert {
  margin-block: 16px;
}
.row + label {
  margin-top: 18px;
}
.row :deep(.ant-input-number-group-wrapper) {
  width: 135px;
}
.row a {
  color: var(--ink);
}
p,
small {
  font-size: 13px;
  color: hsl(var(--muted-foreground));
  margin: 5px 0;
  line-height: 1.55;
}
aside {
  border-left: 1px solid var(--rule);
  background: color-mix(in srgb, var(--soft) 43%, transparent);
}
.preview,
.login-preview {
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid #d5deec;
  box-shadow: 0 5px 14px #1c36550a;
  color: #20334f;
  background: #f2f6fc;
}
.browser {
  padding: 10px 10px 0;
  background: #e1e8f1;
  font-size: 11px;
  color: #8296ad;
}
.browser > span {
  white-space: nowrap;
  font-size: 8px;
}
.browser div {
  min-width: 0;
  background: white;
  padding: 6px 12px;
  color: #31435c;
  border-radius: 5px 5px 0 0;
}
.screen {
  display: grid;
  grid-template-columns: 47% 1fr;
  min-height: 195px;
}
.rail {
  background: #172741;
  color: white;
  padding: 18px 12px;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.selected {
  margin: 20px 0;
  padding: 7px 10px;
  background: #2d496f;
  border-radius: 5px;
}
.line {
  height: 6px;
  width: 65%;
  background: #39506d;
  margin: 19px 9px;
  border-radius: 3px;
}
.line:last-child {
  width: 48%;
}
.mini {
  padding: 20px 14px;
  font-size: 12px;
}
.mini div {
  height: 9px;
  background: #dce5f3;
  margin: 18px 0;
  border-radius: 2px;
}
.mini div:nth-child(even) {
  width: 67%;
}
.login-preview {
  margin-top: 20px;
  background: #e5edfd center/cover;
  padding: 22px 18px;
  display: grid;
  gap: 36px;
  overflow-wrap: anywhere;
}
.login-preview > span {
  font-size: 12px;
}
@media (width < 1330px) {
  .workspace {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
  nav {
    display: flex;
    overflow: auto;
  }
  nav button {
    flex: 1;
    justify-content: center;
  }
}
@media (width < 1010px) {
  .appearance {
    grid-template-columns: minmax(0, 1fr);
  }
  aside {
    border-left: 0;
    border-top: 1px solid var(--rule);
  }
}
@media (width >= 940px) {
  .mobile-nav {
    display: none;
  }
}
@media (width < 940px) {
  nav {
    display: none;
  }
}
@media (width < 600px) {
  section,
  aside,
  .heading {
    padding: 16px;
  }
  .asset {
    gap: 6px;
    flex-wrap: wrap;
  }
  .row {
    gap: 8px;
  }
  .heading {
    gap: 2px;
  }
  nav button {
    padding: 10px;
  }
  .rail {
    padding: 14px 6px;
  }
  .row > div:first-child {
    min-width: 130px;
  }
}
</style>
