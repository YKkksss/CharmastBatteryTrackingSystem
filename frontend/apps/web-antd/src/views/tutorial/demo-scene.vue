<script setup lang="ts">
import type { Step } from './lessons';

import { computed, ref, useTemplateRef } from 'vue';

import { MousePointer2 } from '@vben/icons';
import { usePreferences } from '@vben/preferences';
import { useResizeObserver } from '@vueuse/core';

const props = defineProps<{
  step: Step;
  progress: number;
  overview: boolean;
}>();
const { isDark } = usePreferences();
const stage = useTemplateRef<HTMLElement>('stage');
const width = ref(800);
const height = ref(450);
const legacy = computed(() => props.step.frame.startsWith('legacy-'));
const actual = computed(() => props.step.frame.startsWith('actual-'));
const sourceWidth = computed(() => (legacy.value ? 2320 : actual.value ? 2560 : 1520));
const sourceHeight = computed(() => (legacy.value ? 1309 : actual.value ? 1249 : 940));
const imageExtension = computed(() => (legacy.value || actual.value ? 'png' : 'webp'));
const image = computed(
  () =>
    `${import.meta.env.BASE_URL}tutorial/steps/${isDark.value ? 'dark' : 'light'}/${props.step.frame}.${imageExtension.value}?v=ut-1`,
);
useResizeObserver(stage, ([entry]) => {
  if (entry?.contentRect.width) {
    width.value = entry.contentRect.width;
    height.value = entry.contentRect.height;
  }
});

const camera = computed(() => {
  const [x, y, w, h] = props.step.view ?? props.step.target;
  const full = Math.min(
    width.value / sourceWidth.value,
    height.value / sourceHeight.value,
  );
  const create = props.step.frame.startsWith('create-');
  const copy = props.step.frame.startsWith('copy-');
  const dialog = (create || copy) && width.value >= 550;
  const zoom = dialog
    ? Math.min(
        1,
        width.value / (create ? 692 : 592),
        height.value / (create ? 548 : 680),
      )
    : legacy.value || actual.value || props.step.view
      ? Math.min(1, (width.value - 30) / w, (height.value - 30) / h)
      : Math.min(1, (width.value - 30) / Math.max(w, copy ? 345 : 0));
  const scale = props.overview ? full : Math.max(full, zoom);
  const offset = (size: number, viewport: number, center: number) =>
    size * scale <= viewport
      ? (viewport - size * scale) / 2
      : Math.min(
          0,
          Math.max(viewport - size * scale, viewport / 2 - center * scale),
        );
  const focusX = copy ? Math.max(685, x + w / 2) : x + w / 2;
  const left = offset(
    sourceWidth.value,
    width.value,
    dialog ? sourceWidth.value / 2 : focusX,
  );
  const top = offset(
    sourceHeight.value,
    height.value,
    dialog ? sourceHeight.value / 2 : y + h / 2,
  );
  return { left, top, scale };
});
const position = computed(() => {
  const { left, top, scale } = camera.value;
  const [x, y, w, h] = props.step.target;
  return {
    left: left + x * scale + 'px',
    top: top + y * scale + 'px',
    width: w * scale + 'px',
    height: h * scale + 'px',
  };
});
const typing = computed(
  () =>
    ['create-model', 'copy-name', 'edit-title'].includes(props.step.frame) &&
    props.progress > 0 &&
    props.progress < 0.42,
);
</script>

<template>
  <div ref="stage" class="stage">
    <img
      :src="image"
      :alt="step.title"
      :style="{
        transform:
          'translate(' +
          camera.left +
          'px, ' +
          camera.top +
          'px) scale(' +
          camera.scale +
          ')',
      }"
      draggable="false"
      :width="sourceWidth"
      :height="sourceHeight"
    />
    <div class="hit" :style="position" aria-hidden="true">
      <div
        v-if="typing"
        class="typing bg-card"
        :style="{ width: Math.min(1, (0.42 - progress) / 0.26) * 100 + '%' }"
      ></div>
      <div class="pointer">
        <span :class="{ pulse: progress >= 0.13 && progress < 0.24 }"></span>
        <MousePointer2 :size="24" fill="#172947" stroke="white" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.stage {
  position: relative;
  height: clamp(365px, 65cqw, 576px);
  overflow: hidden;
  background: hsl(var(--muted));
  isolation: isolate;
  user-select: none;
}
:fullscreen .stage {
  height: 100%;
  min-height: 280px;
}
.stage img {
  position: absolute;
  top: 0;
  left: 0;
  width: auto;
  height: auto;
  max-width: none;
  max-height: none;
  transform-origin: 0 0;
}
.hit {
  position: absolute;
  border-radius: 5px;
  outline: 2px solid #377ef6;
  outline-offset: 3px;
  box-shadow:
    0 0 0 9px #377ef62b,
    0 0 0 2000px #11243d0d;
}
.typing {
  position: absolute;
  inset: 7% 2px 7% auto;
  max-width: calc(100% - 4px);
  border-left: 1px solid #377ef6;
}
.pointer {
  position: absolute;
  right: -10px;
  bottom: -12px;
  filter: drop-shadow(0 2px 3px #10295345);
}
.pointer span {
  position: absolute;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  top: -13px;
  left: -13px;
  transform: scale(0.1);
  opacity: 0;
  background: #368bff66;
}
.pointer .pulse {
  transform: scale(1);
  opacity: 1;
}
@media (prefers-reduced-motion: no-preference) {
  .stage img {
    transition: transform 0.38s ease;
  }
  .hit {
    transition:
      left 0.38s ease,
      top 0.38s ease,
      width 0.38s ease,
      height 0.38s ease;
  }
  .pointer span {
    transition:
      transform 0.35s,
      opacity 0.25s;
  }
}
@media (prefers-reduced-motion: reduce) {
  .typing {
    display: none;
  }
}
</style>
