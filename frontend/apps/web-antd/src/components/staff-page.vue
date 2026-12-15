<script lang="ts" setup>
import { Page } from '@vben/common-ui';

defineProps<{ wide?: boolean }>();
</script>

<template>
  <Page content-class="!p-0">
    <div class="staff-page-content" :class="{ wide }">
      <slot></slot>
    </div>
  </Page>
</template>

<style scoped>
.staff-page-content {
  --staff-page-gutter: clamp(64px, 5vw, 72px);

  width: min(
    var(--staff-page-max, 1440px),
    calc(100% - var(--staff-page-gutter) - var(--staff-page-gutter))
  );
  min-width: 0;
  margin-inline: auto;
  padding-block: 30px 32px;
}

.staff-page-content.wide {
  --staff-page-max: 1640px;
}

@media (width < 1280px) {
  .staff-page-content {
    --staff-page-gutter: clamp(24px, calc(15vw - 128px), 64px);
  }
}
</style>
