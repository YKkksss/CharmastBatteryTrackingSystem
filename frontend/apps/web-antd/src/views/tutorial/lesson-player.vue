<script setup lang="ts">
import type { Lesson } from './lessons';
import { computed, onDeactivated, ref, useTemplateRef, watch } from 'vue';
import {
  ChevronLeft,
  ChevronRight,
  LocateFixed,
  Maximize,
  Minimize,
  Monitor,
  Pause,
  Play,
  RotateCw,
} from '@vben/icons';
import { useEventListener } from '@vueuse/core';
import DemoScene from './demo-scene.vue';

const props = defineProps<{ lesson: Lesson }>();
const index = defineModel<number>({ required: true });
const player = useTemplateRef<HTMLElement>('player');
const expanded = ref(false);
const overview = ref(false);
const zoomLabel = computed(() =>
  overview.value ? '聚焦操作区域' : '查看完整页面',
);
const stepDuration = 3000;
const playing = ref(true);
let stamp = 0;
const progress = ref(0);
const speed = ref(1);
const step = computed(() => props.lesson.steps[index.value]!);
const last = computed(() => index.value === props.lesson.steps.length - 1);
const finished = computed(() => last.value && progress.value >= 1);
const playLabel = computed(() =>
  playing.value ? '暂停' : finished.value ? '重新播放' : '播放',
);
function jump(to: number) {
  if (finished.value) playing.value = true;
  stamp = performance.now();
  index.value = to;
  progress.value = 0;
}
function replay() {
  jump(0);
  playing.value = true;
}
function toggle() {
  if (finished.value) replay();
  else playing.value = !playing.value;
}
function pause() {
  playing.value = false;
}
watch(
  playing,
  (active, _, cleanup) => {
    if (!active) return;
    stamp = performance.now();
    const timer = window.setInterval(() => {
      const now = performance.now();
      progress.value = Math.min(
        1,
        progress.value + ((now - stamp) * speed.value) / stepDuration,
      );
      stamp = now;
      if (progress.value < 1) return;
      if (last.value) pause();
      else {
        progress.value = 0;
        index.value++;
      }
    }, 50);
    cleanup(() => window.clearInterval(timer));
  },
  { immediate: true },
);
useEventListener(document, 'visibilitychange', () => {
  if (document.hidden) pause();
});
useEventListener(window, 'beforeprint', pause);
useEventListener(document, 'fullscreenchange', () => {
  expanded.value = document.fullscreenElement === player.value;
});
onDeactivated(pause);
async function fullscreen() {
  if (expanded.value) await document.exitFullscreen();
  else await player.value?.requestFullscreen();
}
defineExpose({ jump, pause });
</script>
<template>
  <section ref="player" class="player bg-card" aria-label="互动演示">
    <div class="scene">
      <DemoScene :step="step" :progress="progress" :overview="overview" />
    </div>
    <div class="segments">
      <button
        v-for="(item, i) in lesson.steps"
        :key="item.title"
        type="button"
        :title="item.title"
        :aria-label="item.title"
        :aria-current="i === index ? 'step' : undefined"
        @click="jump(i)"
      >
        <span
          ><i
            :style="{
              width:
                (i < index
                  ? 100
                  : i === index
                    ? Math.max(4, progress * 100)
                    : 0) + '%',
            }"
          ></i
        ></span>
      </button>
    </div>
    <div class="tools">
      <button
        type="button"
        title="上一步"
        aria-label="上一步"
        :disabled="!index"
        @click="jump(index - 1)"
      >
        <ChevronLeft />
      </button>
      <button
        type="button"
        class="play"
        :title="playLabel"
        :aria-label="playLabel"
        @click="toggle"
      >
        <Pause v-if="playing" /><RotateCw v-else-if="finished" /><Play
          v-else
          fill="currentColor"
        />
      </button>
      <button
        type="button"
        title="下一步"
        aria-label="下一步"
        :disabled="last"
        @click="jump(index + 1)"
      >
        <ChevronRight />
      </button>
      <span class="count text-muted-foreground"
        >{{ index + 1 }} / {{ lesson.steps.length }}</span
      >
      <select
        v-model="speed"
        aria-label="播放速度"
        title="播放速度"
        class="bg-card"
      >
        <option v-for="rate in [0.5, 1, 1.5, 2]" :key="rate" :value="rate">
          {{ rate }}×
        </option>
      </select>
      <button
        title="从头重播"
        type="button"
        aria-label="从头重播"
        @click="replay"
      >
        <RotateCw />
      </button>
      <button
        type="button"
        :title="zoomLabel"
        :aria-label="zoomLabel"
        @click="overview = !overview"
      >
        <LocateFixed v-if="overview" /><Monitor v-else />
      </button>
      <button
        v-if="player?.ownerDocument.fullscreenEnabled"
        type="button"
        :title="expanded ? '退出全屏' : '全屏'"
        :aria-label="expanded ? '退出全屏' : '全屏'"
        @click="fullscreen"
      >
        <Minimize v-if="expanded" /><Maximize v-else />
      </button>
    </div>
    <div
      class="explanation border-border"
      aria-live="polite"
      aria-atomic="true"
    >
      <b class="number">{{ String(index + 1).padStart(2, '0') }}</b>
      <div>
        <h3>{{ step.title }}</h3>
        <p class="text-muted-foreground">{{ step.detail }}</p>
      </div>
    </div>
  </section>
</template>
<style scoped>
.player {
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  overflow: hidden;
  container-type: inline-size;
}
.player:fullscreen {
  display: flex;
  flex-direction: column;
  overflow: auto;
  border: none;
  border-radius: 0;
}
.player:fullscreen .scene {
  flex: 1;
}
.segments,
.tools,
.explanation {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-inline: 22px;
}
.segments {
  padding-top: 9px;
  gap: 5px;
}
button {
  display: grid;
  place-items: center;
  cursor: pointer;
  color: inherit;
}
button:disabled {
  opacity: 0.3;
  cursor: not-allowed;
}
.segments button {
  flex: 1;
  height: 20px;
}
.segments span,
.segments i {
  display: block;
  width: 100%;
  height: 5px;
  border-radius: 4px;
  background: hsl(var(--muted));
}
.segments i,
.play {
  background: #2464df;
  color: white;
}
.segments button:is(:hover, [aria-current]) span {
  background: #b5cffb;
}
.tools {
  padding-block: 5px 15px;
  gap: 8px;
}
.tools button,
.tools select {
  height: 34px;
  min-width: 34px;
  border-radius: 6px;
}
.tools button:hover:not(:disabled),
.tools select:hover {
  background: hsl(var(--muted));
}
.tools .play {
  width: 38px;
  height: 38px;
  border-radius: 50%;
}
.tools .play:hover:not(:disabled) {
  background: #134dbc;
}
.tools svg {
  width: 18px;
  height: 18px;
}
.tools select {
  margin-left: auto;
  font-size: 13px;
  cursor: pointer;
  padding: 0 3px;
}
.count {
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  margin-left: 6px;
  white-space: nowrap;
}
.explanation {
  align-items: start;
  padding-block: 19px 20px;
  gap: 14px;
  border-top-width: 1px;
  min-height: 128px;
}
.number {
  background: #e2f5ef;
  color: #087761;
  font-size: 14px;
  padding: 5px 8px;
  border-radius: 6px;
}
h3 {
  font-size: 16px;
  font-weight: 600;
  line-height: 28px;
  margin: 0;
}
p {
  font-size: 14px;
  line-height: 1.85;
  margin: 5px 0 0;
}
@container (width<500px) {
  .tools,
  .segments,
  .explanation {
    padding-inline: 12px;
  }
  .tools {
    gap: 3px;
  }
  .count {
    margin-left: 0;
    font-size: 12px;
  }
  .tools button {
    min-width: 29px;
  }
  .tools select {
    padding: 0;
  }
  .explanation {
    gap: 9px;
  }
}
@container (width<355px) {
  .count {
    display: none;
  }
}
</style>
