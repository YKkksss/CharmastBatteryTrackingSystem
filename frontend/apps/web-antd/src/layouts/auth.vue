<script lang="ts" setup>
import { AuthPageLayout } from '@vben/layouts';
import { preferences } from '@vben/preferences';

import { $t } from '#/locales';
</script>

<template>
  <AuthPageLayout
    :app-name="preferences.app.name"
    :copyright="false"
    :page-description="$t('page.auth.coverDescription')"
    :page-title="$t('page.auth.coverTitle')"
    :toolbar-list="['language', 'theme']"
    layout="panel-right"
  />
</template>
