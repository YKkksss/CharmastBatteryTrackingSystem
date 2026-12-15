<script setup lang="ts">
defineProps<{ type: string }>();
</script>
<template>
  <span class="file-badge" :class="{ pdf: type === 'application/pdf' }">{{
    type.split('/')[1]?.toUpperCase()
  }}</span>
</template>
<style scoped>
.file-badge {
  display: inline-grid;
  flex: none;
  place-items: center;
  width: 3.4em;
  height: 4em;
  background: #e3f5f1;
  color: #087864;
  font-size: 10px;
  font-weight: 700;
  border-radius: 4px;
  clip-path: polygon(0 0, 72% 0, 100% 24%, 100% 100%, 0 100%);
  position: relative;
  padding-top: 0.6em;
}
.file-badge::before {
  content: '';
  position: absolute;
  top: 0;
  right: 0;
  width: 28%;
  height: 24%;
  background: currentColor;
  opacity: 0.22;
  border-bottom-left-radius: 3px;
}
.pdf {
  background: #ffebeb;
  color: #c23335;
}
</style>
