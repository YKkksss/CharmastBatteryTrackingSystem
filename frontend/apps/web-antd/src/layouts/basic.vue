<script lang="ts" setup>
import { computed, watch } from 'vue';

import { useWatermark } from '@vben/hooks';
import { BasicLayout, UserDropdown } from '@vben/layouts';
import { preferences } from '@vben/preferences';
import { useUserStore } from '@vben/stores';

import { useAuthStore } from '#/store';

const userStore = useUserStore();
const authStore = useAuthStore();
const { destroyWatermark, updateWatermark } = useWatermark();
const avatar = computed(
  () => userStore.userInfo?.avatar || preferences.app.defaultAvatar,
);

function handleLogout() {
  return authStore.logout();
}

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
    :text="userStore.userInfo?.realName"
    class="pbdmps-admin"
    @clear-preferences-and-logout="handleLogout"
    @logout="handleLogout"
  >
    <template #logo-text>
      <span
        class="pbdmps-brand-title text-foreground truncate font-semibold text-nowrap"
      >
        {{ preferences.app.name }}
      </span>
    </template>
    <template #user-dropdown>
      <UserDropdown
        :avatar
        :text="userStore.userInfo?.realName"
        @clear-preferences-and-logout="handleLogout"
        @logout="handleLogout"
      />
    </template>
  </BasicLayout>
</template>

<style scoped>
.pbdmps-admin :deep([data-layout-region='sidebar'] .pbdmps-brand-title) {
  color: #fff;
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

  padding-block-start: 28px;
}

:global(html:not(.dark) .pbdmps-admin [data-layout-region='scroll']) {
  background-color: #f3f6fb;
}
</style>
