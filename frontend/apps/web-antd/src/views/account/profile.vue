<script setup lang="ts">
import { computed, ref, useTemplateRef } from 'vue';

import {
  History,
  Inbox,
  LayoutGrid,
  LockKeyhole,
  Upload as UploadIcon,
  LogOut,
  Monitor,
  RotateCw,
  UserRoundPen,
} from '@vben/icons';

import { useMediaQuery } from '@vueuse/core';
import {
  Alert,
  Avatar,
  Button,
  message,
  Popconfirm,
  Skeleton,
  Table,
  Upload,
} from 'ant-design-vue';

import {
  getPersonalProfile,
  revokePersonalSession,
  updateAvatar,
} from '#/api/core/auth';
import ChangePasswordDialog from '#/components/change-password-dialog.vue';
import StaffPage from '#/components/staff-page.vue';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';

import { displayTime, useCatalogLoad } from '../catalog/catalog-state';

import EmailDialog from './email-dialog.vue';

const editing = ref(false);
const uploading = ref(false);
const email = useTemplateRef('email');
const auth = useAuthStore();
const password = useTemplateRef('password');
const ending = ref('');
const narrow = useMediaQuery('(max-width: 1339px)');
const { data, error, loading, reload } = useCatalogLoad(
  computed(() => auth.session?.id),
  (_, signal) => getPersonalProfile(signal),
);
const columns = computed(() => [
  { dataIndex: 'current', title: $t('account-security.session') },
  { dataIndex: 'created_at', title: $t('account-security.loginAt') },
  { dataIndex: 'last_seen_at', title: $t('account-security.lastSeen') },
  { dataIndex: 'expires_at', title: $t('account-security.expires') },
  { dataIndex: 'actions', title: $t('account-security.actions') },
]);

async function saveAvatar(file?: File) {
  if (uploading.value) return;
  if (
    file &&
    (file.size > 5 * 1024 * 1024 ||
      !['image/png', 'image/jpeg', 'image/webp'].includes(file.type))
  ) {
    message.error($t('account-security.avatarHint'));
    return;
  }
  uploading.value = true;
  try {
    await updateAvatar(file);
    reload();
    await auth.refreshAccess();
    message.success($t('account-security.avatarSaved'));
  } catch {
    return;
  } finally {
    uploading.value = false;
  }
}

function selectAvatar(file: File) {
  void saveAvatar(file);
  return false;
}

async function endSession(id: string) {
  if (ending.value) return;
  ending.value = id;
  try {
    await revokePersonalSession(id);
    message.success($t('account-security.ended'));
  } finally {
    ending.value = '';
    reload();
  }
}
</script>

<template>
  <StaffPage wide>
    <h1 class="mb-5 text-2xl font-semibold">
      {{ $t('account-security.profile') }}
    </h1>
    <div class="profile-layout">
      <nav class="profile-nav" :aria-label="$t('account-security.profile')">
        <button
          type="button"
          :aria-current="!editing ? 'page' : undefined"
          @click="editing = false"
        >
          <LayoutGrid class="size-4" />{{ $t('account-security.overview') }}
        </button>
        <button
          type="button"
          :aria-current="editing ? 'page' : undefined"
          @click="editing = true"
        >
          <UserRoundPen class="size-4" />{{ $t('account-security.edit') }}
        </button>
      </nav>
      <Alert v-if="error" :message="error" show-icon type="error">
        <template #action>
          <Button size="small" @click="reload">{{
            $t('account-security.refresh')
          }}</Button>
        </template>
      </Alert>
      <Skeleton v-else-if="!data" active />
      <div v-else class="profile overflow-hidden rounded-lg border bg-card">
        <section>
          <div class="identity flex flex-wrap items-center gap-5">
            <Avatar
              :src="data.avatar || undefined"
              :size="72"
              class="avatar shrink-0"
            >
              {{ data.display_name.slice(0, 1).toUpperCase() }}
            </Avatar>
            <div class="min-w-0 flex-1">
              <h2 class="name">{{ data.display_name }}</h2>
              <p v-if="editing" class="text-sm text-muted-foreground">
                {{ $t('account-security.avatarHint') }}
              </p>
              <div
                v-else
                class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
              >
                <span>{{ $t(`account-security.${data.role}`) }}</span>
                <span class="status">{{ $t('account-security.active') }}</span>
              </div>
            </div>
            <div v-if="editing" class="photo-actions flex flex-wrap gap-2">
              <Upload
                accept="image/jpeg,image/png,image/webp"
                :before-upload="selectAvatar"
                :show-upload-list="false"
                :disabled="uploading"
              >
                <Button :loading="uploading">
                  <template #icon><UploadIcon class="size-4" /></template>
                  {{ $t('account-security.upload') }}
                </Button>
              </Upload>
              <Button
                v-if="data.avatar"
                :disabled="uploading"
                @click="saveAvatar()"
              >
                <template #icon><RotateCw class="size-4" /></template>
                {{ $t('account-security.restore') }}
              </Button>
            </div>
            <Button v-else class="edit-shortcut" @click="editing = true">
              <template #icon><UserRoundPen class="size-4" /></template>
              {{ $t('account-security.editProfile') }}
            </Button>
          </div>
          <dl v-if="!editing" class="details">
            <div>
              <dt><UserRoundPen />{{ $t('account-security.username') }}</dt>
              <dd>{{ data.username }}</dd>
            </div>
            <div>
              <dt><Inbox />{{ $t('account-security.email') }}</dt>
              <dd :class="{ 'text-muted-foreground': !data.email }">
                {{ data.email || $t('account-security.unbound') }}
              </dd>
            </div>
            <div>
              <dt><History />{{ $t('account-security.created') }}</dt>
              <dd>{{ displayTime(data.created_at) }}</dd>
            </div>
          </dl>
        </section>
        <section v-if="editing" class="settings">
          <div class="setting">
            <span class="setting-icon"><Inbox class="size-5" /></span>
            <div class="min-w-0 flex-1">
              <h3>{{ $t('account-security.email') }}</h3>
              <p>{{ data.email || $t('account-security.unbound') }}</p>
            </div>
            <Button @click="email?.open()">
              <template #icon><Inbox class="size-4" /></template>
              {{
                $t(
                  data.email
                    ? 'account-security.replace'
                    : 'account-security.bind',
                )
              }}
            </Button>
          </div>
          <div class="setting">
            <span class="setting-icon"><LockKeyhole class="size-5" /></span>
            <div class="min-w-0 flex-1">
              <h3>{{ $t('account-security.password') }}</h3>
              <p>{{ $t('account-security.sessionNotice') }}</p>
            </div>
            <Button @click="password?.open(data.email)">
              <template #icon><LockKeyhole class="size-4" /></template>
              {{ $t('account-security.changePassword') }}
            </Button>
          </div>
        </section>
        <section v-else class="sessions">
          <div class="mb-5 flex items-center justify-between gap-2">
            <h2 class="flex items-center gap-2 text-lg font-semibold">
              {{ $t('account-security.sessions') }}
              <span class="count">{{ data.sessions.length }}</span>
            </h2>
            <Button :loading="loading" @click="reload">
              <template #icon><RotateCw class="size-4" /></template>
              {{ $t('account-security.refresh') }}
            </Button>
          </div>
          <Table
            row-key="id"
            :columns="columns"
            :data-source="data.sessions"
            :pagination="{ hideOnSinglePage: true, pageSize: 10 }"
            :show-header="!narrow"
            :class="{ 'compact-sessions': narrow }"
          >
            <template #bodyCell="{ column, record, text }">
              <template v-if="column.dataIndex === 'current'">
                <span class="session-kind" :class="{ current: record.current }">
                  <span class="session-icon"><Monitor class="size-4" /></span>
                  {{
                    $t(
                      record.current
                        ? 'account-security.current'
                        : 'account-security.other',
                    )
                  }}
                </span>
              </template>
              <template v-else-if="column.dataIndex === 'actions'">
                <span v-if="record.current" class="current-session-action"
                  >—</span
                >
                <Popconfirm
                  v-else
                  :title="
                    $t('account-security.confirmEnd', {
                      time: displayTime(record.created_at),
                    })
                  "
                  @confirm="endSession(record.id)"
                >
                  <Button
                    :loading="ending === record.id"
                    danger
                    type="link"
                    size="small"
                  >
                    <template #icon><LogOut class="size-4" /></template>
                    {{ $t('account-security.end') }}
                  </Button>
                </Popconfirm>
              </template>
              <template v-else>
                <span v-if="narrow" class="text-muted-foreground">{{
                  column.title
                }}</span>
                {{ displayTime(text) }}
              </template>
            </template>
          </Table>
        </section>
      </div>
    </div>
    <EmailDialog ref="email" :bound="!!data?.email" @saved="reload" />
    <ChangePasswordDialog ref="password" />
  </StaffPage>
</template>

<style scoped>
.profile-layout {
  display: grid;
  grid-template-columns: clamp(160px, 11vw, 196px) minmax(0, 1fr);
  align-items: start;
  gap: 24px;
}

.profile-nav {
  display: grid;
  gap: 4px;
  padding: 8px;
  background: hsl(var(--card));
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
}

.profile-nav button {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-radius: 6px;
  color: hsl(var(--foreground));
  font-weight: 500;
  transition: background 150ms;
}

.profile-nav button:hover {
  background: hsl(var(--muted));
}

.profile-nav button[aria-current] {
  color: hsl(var(--primary));
  background: color-mix(in srgb, hsl(var(--primary)) 10%, hsl(var(--card)));
  font-weight: 600;
}

.settings {
  padding: 0 var(--inset);
}

.setting {
  display: flex;
  align-items: center;
  gap: 16px;
  padding-block: 28px;
}

.setting + .setting {
  border-top: 1px solid var(--line);
}

.setting h3 {
  font-size: 16px;
  font-weight: 600;
}

.setting p {
  margin-top: 6px;
  overflow-wrap: anywhere;
  color: hsl(var(--muted-foreground));
}

.setting-icon {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  background: var(--soft);
  color: var(--accent-ink);
  border-radius: 50%;
}

@media (width < 1150px) {
  .profile-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }
  .profile-nav {
    grid-template-columns: repeat(2, 1fr);
    padding: 4px;
  }
  .profile-nav button {
    justify-content: center;
    padding: 9px;
  }
}

.profile {
  --inset: 32px;
  --line: hsl(var(--border));
  --accent-ink: hsl(var(--primary));
  --soft: color-mix(in srgb, var(--accent-ink) 8%, hsl(var(--card)));
  font-variant-numeric: tabular-nums;
}

.identity {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  padding: 32px var(--inset);
  background: var(--soft);
}

.identity::before {
  position: absolute;
  inset: 0;
  z-index: -1;
  content: '';
  background: repeating-radial-gradient(
    ellipse 64% 340% at 94% 278%,
    transparent 0 11px,
    var(--accent-ink) 12px,
    transparent 13px
  );
  mask-image: linear-gradient(100deg, transparent 32%, black);
  opacity: 0.2;
}

.avatar {
  background: var(--accent-ink);
  box-shadow:
    0 0 0 4px hsl(var(--card)),
    0 5px 18px rgb(18 64 130 / 16%);
  font-size: 28px;
  font-weight: 600;
}

.name {
  margin-bottom: 7px;
  font-size: 22px;
  font-weight: 650;
  overflow-wrap: anywhere;
}

.status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border-left: 1px solid color-mix(in srgb, currentColor 20%, transparent);
  padding-left: 12px;
  line-height: 1;
}

.status::before {
  width: 7px;
  height: 7px;
  background: #17aa77;
  border-radius: 50%;
  content: '';
}

.details {
  display: grid;
  grid-template-columns: 1fr 1.25fr 1fr;
  padding: 26px var(--inset);
  gap: 24px;
  margin: 0;
}

.details > div + div {
  padding-left: var(--inset);
  border-left: 1px solid var(--line);
}

dt {
  display: flex;
  align-items: center;
  gap: 7px;
  color: hsl(var(--muted-foreground));
}

dt svg {
  width: 16px;
  height: 16px;
}

dd {
  margin: 8px 0 0;
  font-size: 15px;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.sessions {
  padding: 26px var(--inset) 32px;
  border-top: 1px solid var(--line);
}

.count,
.session-icon {
  display: inline-grid;
  place-items: center;
  background: hsl(var(--muted));
  border-radius: 6px;
}

.count {
  min-width: 24px;
  padding: 1px 6px;
  font-size: 13px;
  color: hsl(var(--muted-foreground));
}

.session-kind {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-weight: 500;
}

.session-icon {
  width: 32px;
  height: 32px;
  color: hsl(var(--muted-foreground));
}

.current .session-icon {
  color: var(--accent-ink);
  background: var(--soft);
}

.sessions :deep(.ant-table-cell) {
  text-align: left !important;
}

.sessions :deep(.ant-table-cell:last-child) {
  text-align: right !important;
}

.sessions :deep(.ant-table-thead > tr > th::before) {
  display: none;
}

.compact-sessions :deep(.ant-table-row) {
  display: block;
  padding: 12px 0;
  border-top: 1px solid var(--line);
}

.compact-sessions :deep(.ant-table-row > td) {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px;
  padding: 5px 0;
  border: 0;
}

.compact-sessions :deep(.ant-table-row > td:has(.current-session-action)) {
  display: none;
}

@media (width < 900px) {
  .profile {
    --inset: 20px;
  }
  .details {
    grid-template-columns: 1fr;
    gap: 16px;
    padding-block: 20px;
  }
  .details > div + div {
    padding: 0;
    border: none;
  }
  .details > div {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }
  dd {
    margin: 0;
    font-size: 14px;
  }
}

@media (width < 600px) {
  .identity {
    padding-block: 24px;
  }
  .name {
    font-size: 19px;
  }
  .setting {
    flex-wrap: wrap;
    gap: 12px;
    padding-block: 20px;
  }
  .setting-icon {
    display: none;
  }
  .setting > div {
    flex-basis: 100%;
  }
  .photo-actions,
  .edit-shortcut {
    width: 100%;
    height: 40px;
  }
  .sessions {
    padding-block: 20px 8px;
  }
}
</style>
