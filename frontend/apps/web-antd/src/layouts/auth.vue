<script lang="ts" setup>
import { AuthPageLayout } from '@vben/layouts';
import { preferences } from '@vben/preferences';

import PlatformMark from '#/components/platform-mark.vue';
import { $t } from '#/locales';
</script>

<template>
  <AuthPageLayout
    :app-name="preferences.app.name"
    :copyright="false"
    :page-description="$t('page.auth.coverDescription')"
    :toolbar-list="['language', 'theme']"
    layout="panel-right"
  >
    <template #logo>
      <div
        class="absolute left-5 top-5 z-10 flex items-center gap-3 text-foreground sm:left-6 sm:top-6"
      >
        <PlatformMark />
        <p class="text-lg font-semibold sm:text-xl">
          {{ preferences.app.name }}
        </p>
      </div>
    </template>
  </AuthPageLayout>
</template>
