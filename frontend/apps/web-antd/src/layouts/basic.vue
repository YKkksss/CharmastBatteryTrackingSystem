<script lang="ts" setup>
import { computed, useTemplateRef, watch } from 'vue';
import { RouterLink, useRouter } from 'vue-router';

import { useWatermark } from '@vben/hooks';
import { LockKeyhole, UserRoundPen } from '@vben/icons';
import { BasicLayout, UserDropdown } from '@vben/layouts';
import { preferences } from '@vben/preferences';
import { useAccessStore, useUserStore } from '@vben/stores';

import { useEventListener } from '@vueuse/core';

import ChangePasswordDialog from '#/components/change-password-dialog.vue';
import PlatformMark from '#/components/platform-mark.vue';
import MessageBell from '#/components/message-bell.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';
import { staffHomePath } from '#/router/page-access';
import { useAuthStore } from '#/store';

import { platform } from '#/api/core/platform';

const shortName = computed(() => platform.value.appearance.name);
const serviceName = '电池资料与追溯服务';
const userStore = useUserStore();
const authStore = useAuthStore();
const accessStore = useAccessStore();
const { allowsPage } = useStaffPermissions();
const homePath = computed(() =>
  staffHomePath(accessStore.accessMenus, preferences.app.defaultHomePath),
);
const { destroyWatermark, updateWatermark } = useWatermark();
const avatar = computed(
  () => userStore.userInfo?.avatar || preferences.app.defaultAvatar,
);
const passwordDialog = useTemplateRef('passwordDialog');
const router = useRouter();
const userMenus = computed(() => [
  {
    handler: () => router.push({ name: 'PersonalProfile' }),
    icon: UserRoundPen,
    text: $t('account-security.profile'),
  },
  {
    handler: () => passwordDialog.value?.open(),
    icon: LockKeyhole,
    text: $t('account-security.changePassword'),
  },
]);

function handleLogout() {
  return authStore.logout();
}

useEventListener(window, 'focus', () => {
  if (authStore.session && authStore.session.user.role !== 'super_admin') {
    void authStore.refreshAccess();
  }
});

watch(
  () =>
    [
      preferences.app.watermark,
      preferences.app.watermarkContent,
      userStore.userInfo?.username,
      userStore.userInfo?.realName,
    ] as const,
  ([enabled, content, username, realName]) => {
    if (enabled) {
      return updateWatermark({
        content: content || [username, realName].filter(Boolean).join(' · '),
      });
    }
    destroyWatermark();
  },
  { immediate: true },
);
</script>

<template>
  <BasicLayout
    :avatar
    :logo-text="shortName"
    :sidebar-logo-height="112"
    :text="userStore.userInfo?.realName"
    class="pbdmps-admin"
    @clear-preferences-and-logout="handleLogout"
    @logout="handleLogout"
  >
    <template #sidebar-logo="{ collapsed }">
      <RouterLink
        :to="homePath"
        :aria-label="shortName"
        class="platform-sidebar-brand"
        :class="{ 'is-collapsed': collapsed }"
      >
        <span class="platform-sidebar-line">
          <PlatformMark :src="platform.appearance.logo" />
          <span
            v-if="!collapsed"
            class="platform-sidebar-title"
            :title="shortName"
          >
            {{ shortName }}
          </span>
        </span>
        <span v-if="!collapsed" class="platform-sidebar-service">{{
          serviceName
        }}</span>
      </RouterLink>
    </template>
    <template #logo-text>
      <span
        class="inline-flex items-center gap-2 font-semibold text-foreground"
      >
        <PlatformMark :src="platform.appearance.logo" />
        {{ shortName }}
      </span>
    </template>
    <template #notification>
      <MessageBell v-if="allowsPage('page.messages')" />
    </template>
    <template #user-dropdown>
      <UserDropdown
        :avatar
        :menus="userMenus"
        :text="userStore.userInfo?.realName"
        @clear-preferences-and-logout="handleLogout"
        @logout="handleLogout"
      />
    </template>
  </BasicLayout>
  <ChangePasswordDialog ref="passwordDialog" />
</template>

<style scoped>
.pbdmps-admin {
  --admin-workspace-background: hsl(var(--background-deep));

  background-color: var(--admin-workspace-background);
}

:global(html:not(.dark) .pbdmps-admin) {
  --admin-workspace-background: #f3f6fb;
}

.pbdmps-admin :deep([data-layout-region='scroll']) {
  background-color: var(--admin-workspace-background);
}

.platform-sidebar-brand {
  display: flex;
  height: 100%;
  flex-direction: column;
  gap: 16px;
  padding: 22px clamp(12px, calc((100% - 158px) / 2), 24px) 12px;
  color: #fff;
}

.platform-sidebar-brand.is-collapsed {
  align-items: center;
  justify-content: center;
  padding: 0;
}

.platform-sidebar-brand:focus-visible {
  outline: 2px solid #95baff;
  outline-offset: -4px;
}

.platform-sidebar-line {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}

.platform-sidebar-title {
  overflow: hidden;
  font-size: 15px;
  font-weight: 700;
  line-height: 1.35;
  text-overflow: ellipsis;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.platform-sidebar-service {
  color: #b1c3dc;
  font-size: 11px;
  letter-spacing: 0.08em;
  line-height: 1.5;
}

.pbdmps-admin :deep([data-layout-region='sidebar']),
.pbdmps-admin :deep([data-layout-region='sidebar'] [role='menu']) {
  --accent: 218.68deg 47.5% 31.37%;
  --accent-foreground: 217.5deg 50% 96.86%;
  --foreground: var(--accent-foreground);
  --sidebar: 218.57deg 47.73% 17.25%;
  --sidebar-deep: var(--sidebar);
  --menu: var(--sidebar);
}

.pbdmps-admin :deep([data-layout-region='sidebar'] [role='menu']) {
  --menu-item-active-color: hsl(var(--accent-foreground));
  --menu-item-active-background-color: hsl(var(--accent));
}

.pbdmps-admin
  :deep(
    [data-layout-region='sidebar'] [role='menu'].is-vertical:not(.is-collapse)
  ) {
  --menu-item-height: 46px;
  --menu-item-indent: 30px;
  --menu-item-margin-x: 14px;
  --menu-item-margin-y: 6px;
  --menu-item-padding-y: 0px;

  padding-block-start: 6px;
}
</style>
