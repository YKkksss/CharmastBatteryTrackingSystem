<script lang="ts" setup>
import { BatteryCharging } from '@vben/icons';
defineProps<{ src?: string }>();
</script>

<template>
  <img
    v-if="src"
    :src="src"
    alt=""
    class="size-[34px] shrink-0 rounded-md object-contain"
  />
  <span v-else class="platform-mark" aria-hidden="true">
    <BatteryCharging :size="19" />
  </span>
</template>

<style scoped>
.platform-mark {
  display: inline-grid;
  width: 34px;
  height: 34px;
  flex: none;
  place-items: center;
  border: 1px solid #476495;
  border-radius: 10px;
  background: #25436e;
  color: #e1edff;
}
</style>
