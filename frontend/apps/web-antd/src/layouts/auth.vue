<script lang="ts" setup>
import { AuthPageLayout } from '@vben/layouts';
import { platform } from '#/api/core/platform';

import PlatformMark from '#/components/platform-mark.vue';
import { $t } from '#/locales';
</script>

<template>
  <AuthPageLayout
    :app-name="platform.appearance.name"
    :copyright="!!platform.appearance.copyright"
    :class="{ customized: !!platform.appearance.background }"
    :style="{ '--cover': 'url(' + platform.appearance.background + ')' }"
    :page-description="$t('page.auth.coverDescription')"
    :toolbar-list="['language', 'theme']"
    layout="panel-right"
  >
    <template #copyright>{{ platform.appearance.copyright }}</template>
    <template #logo>
      <div
        class="absolute left-5 top-5 z-10 flex items-center gap-3 text-foreground sm:left-6 sm:top-6"
      >
        <PlatformMark
          :src="platform.appearance.login_logo || platform.appearance.logo"
        />
        <p class="text-lg font-semibold sm:text-xl">
          {{ platform.appearance.name }}
        </p>
      </div>
    </template>
  </AuthPageLayout>
</template>
<style scoped>
.customized :deep(.login-background) {
  background: var(--cover) center / cover no-repeat;
}
.customized :deep(.login-background + div) {
  visibility: hidden;
}
</style>
