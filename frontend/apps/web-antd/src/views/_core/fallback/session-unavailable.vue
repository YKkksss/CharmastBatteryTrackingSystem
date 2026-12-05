<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { Fallback } from '@vben/common-ui';
import { preferences } from '@vben/preferences';

import { RotateCw } from '@vben/icons';
import { Button } from 'ant-design-vue';

import { $t } from '#/locales';
import { safeReturnPath } from '#/router/return-path';

const route = useRoute();
const router = useRouter();
const retrying = ref(false);
let retryTimer: number | undefined;

async function retryConnection() {
  if (retrying.value) return;
  window.clearTimeout(retryTimer);
  retrying.value = true;
  try {
    await router.replace(
      safeReturnPath(route.query.redirect, preferences.app.defaultHomePath),
    );
  } finally {
    retrying.value = false;
  }
}

onMounted(() => {
  retryTimer = window.setTimeout(() => void retryConnection(), 1500);
});

onBeforeUnmount(() => window.clearTimeout(retryTimer));
</script>

<template>
  <main class="h-dvh">
    <Fallback
      :description="$t('page.auth.sessionUnavailable')"
      :title="$t('page.auth.sessionUnavailableTitle')"
      status="offline"
    >
      <template #action>
        <Button
          :loading="retrying"
          size="large"
          type="primary"
          @click="retryConnection"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4"
          /></template>
          {{ $t('page.auth.retryConnection') }}
        </Button>
      </template>
    </Fallback>
  </main>
</template>
