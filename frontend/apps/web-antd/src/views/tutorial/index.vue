<script setup lang="ts">
import type { Lesson } from './lessons';
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue';
import { RouterLink, useRoute } from 'vue-router';
import {
  BatteryCharging,
  Bell,
  BookOpenText,
  Building2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Download,
  ExternalLink,
  FolderOpen,
  History,
  InspectionPanel,
  LayoutGrid,
  Link2,
  List,
  Monitor,
  MoonStar,
  Pin,
  QrCode,
  Search,
  SearchX,
  Settings,
  SquarePen,
  Sun,
  UserRoundPen,
} from '@vben/icons';
import { updatePreferences, usePreferences } from '@vben/preferences';
import { Button, Input } from 'ant-design-vue';
import StaffPage from '#/components/staff-page.vue';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { guides } from './guides';
import LegacyGuide from './legacy-guide.vue';
import LessonPlayer from './lesson-player.vue';
import { lessons, searchLessons } from './lessons';

const route = useRoute();
const { isDark } = usePreferences();
const themeLabel = computed(() =>
  isDark.value ? '切换到白天模式' : '切换到夜间模式',
);
const { allowsPage } = useStaffPermissions();
const legacy = computed(() => guides.some((g) => g.id === route.query.guide));
const selected = ref(lessons[0]!);
const frequentIds = new Set([
  'login',
  'workspace',
  'model',
  'qr',
  'publish',
  'export',
  'sites',
]);
const frequent = lessons.filter((lesson) => frequentIds.has(lesson.id));
const directoryLessons = [
  ...frequent,
  ...lessons.filter((lesson) => !frequentIds.has(lesson.id)),
];
const icons: Record<string, typeof Monitor> = {
  login: UserRoundPen,
  workspace: LayoutGrid,
  model: BatteryCharging,
  qr: QrCode,
  publish: SquarePen,
  export: Download,
  sites: Link2,
  brand: Building2,
  template: BookOpenText,
  files: FolderOpen,
  members: UserRoundPen,
  analytics: Monitor,
  messages: Bell,
  audit: InspectionPanel,
  'file-detail': History,
  management: InspectionPanel,
  jobs: List,
  settings: Settings,
};
const lessonIndex = computed(() =>
  lessons.findIndex((l) => l.id === selected.value.id),
);
const step = ref(0);
const query = ref('');
const results = computed(() => searchLessons(query.value));
const player = useTemplateRef<InstanceType<typeof LessonPlayer>>('player');
const directoryOpen = ref(false);
const stepsOpen = ref(false);
const content = useTemplateRef<HTMLElement>('content');
const expanded = ref<number[]>([]);
watch(query, (s) => {
  if (s.trim()) player.value?.pause();
});
function selectChapter(lesson: Lesson) {
  if (lesson.id === selected.value.id && !directoryOpen.value) {
    stepsOpen.value = !stepsOpen.value;
    return;
  }
  choose(lesson);
}
async function choose(lesson: Lesson, index = 0, question?: number) {
  query.value = '';
  stepsOpen.value = true;
  selected.value = lesson;
  step.value = index;
  expanded.value = question === undefined ? [] : [question];
  directoryOpen.value = false;
  await nextTick();
  player.value?.jump(index);
  if (question !== undefined) player.value?.pause();
  const el =
    question === undefined
      ? content.value
      : content.value?.querySelectorAll('details')[question];
  if (
    el &&
    (el.getBoundingClientRect().top < 80 ||
      el.getBoundingClientRect().top > window.innerHeight * 0.42 ||
      question !== undefined)
  )
    el.scrollIntoView({ block: question === undefined ? 'start' : 'center' });
}
function printLesson() {
  window.print();
}
</script>
<template>
  <LegacyGuide v-if="legacy" />
  <StaffPage v-else>
    <div class="manual">
      <header class="top">
        <h1>使用教程</h1>
        <div class="search">
          <Input
            v-model:value="query"
            allow-clear
            size="large"
            placeholder="搜索教程、步骤或常见问题"
            aria-label="搜索教程"
            @keydown.esc="query = ''"
          >
            <template #prefix
              ><Search class="mr-2 text-muted-foreground" :size="16"
            /></template>
          </Input>
        </div>
        <Button
          class="theme-switch"
          :title="themeLabel"
          :aria-label="themeLabel"
          @click="
            updatePreferences({ theme: { mode: isDark ? 'light' : 'dark' } })
          "
        >
          <template #icon>
            <Sun v-if="isDark" :size="18" />
            <MoonStar v-else :size="18" />
          </template>
        </Button>
        <Button title="打印当前章节或保存 PDF" @click="printLesson"
          ><template #icon><Download :size="16" /></template>打印本章</Button
        >
      </header>
      <div v-if="query.trim()" class="results bg-card">
        <div class="between">
          <h2>搜索结果 · {{ results.length }}</h2>
          <Button @click="query = ''">返回教程</Button>
        </div>
        <div v-if="!results.length" class="empty text-muted-foreground">
          <SearchX :size="36" />没有匹配的内容，试试「型号」「复用」或「审核」
        </div>
        <button
          v-for="result in results"
          :key="result.lesson.id + result.title"
          type="button"
          @click="
            choose(
              result.lesson,
              'step' in result ? result.step : 0,
              'question' in result ? result.question : undefined,
            )
          "
        >
          <small class="text-muted-foreground"
            >{{ result.lesson.title }} /
            {{ 'question' in result ? '常见问题' : '教程' }}</small
          ><b>{{ result.title }}</b
          ><span>{{ result.text }}</span>
        </button>
      </div>
      <div v-show="!query.trim()" class="layout">
        <nav
          aria-label="教程目录"
          class="directory bg-card"
          :class="{ open: directoryOpen }"
        >
          <button
            type="button"
            class="mobile-menu"
            :aria-expanded="directoryOpen"
            @click="directoryOpen = !directoryOpen"
          >
            <List :size="18" /> 教程目录 · {{ selected.title }}
            <ChevronDown :size="16" />
          </button>
          <div class="links">
            <div class="nav-heading">
              <Pin :size="16" />常用模块
              <span class="text-muted-foreground">{{ frequent.length }} 章</span>
            </div>
            <template v-for="(lesson, i) in directoryLessons" :key="lesson.id">
              <hr v-if="i === frequent.length" class="group-divider" />
              <button
                class="chapter"
                type="button"
                :aria-current="selected.id === lesson.id ? 'page' : undefined"
                :aria-expanded="stepsOpen && selected.id === lesson.id"
                @click="selectChapter(lesson)"
              >
                <component :is="icons[lesson.id] ?? BookOpenText" :size="17" />
                <span>{{ lesson.title }}</span>
                <ChevronRight :size="15" />
              </button>
              <div v-if="stepsOpen && selected.id === lesson.id" class="steps">
                <button
                  v-for="(item, n) in lesson.steps"
                  :key="item.title"
                  type="button"
                  :aria-current="step === n ? 'step' : undefined"
                  class="text-muted-foreground"
                  @click="choose(lesson, n)"
                >
                  {{ item.title }}
                </button>
              </div>
            </template>
            <RouterLink
              :to="{ path: route.path, query: { guide: 'priority' } }"
              class="history text-muted-foreground"
              ><History :size="16" />历史图文手册<ChevronRight :size="15"
            /></RouterLink>
          </div>
        </nav>
        <article ref="content">
          <div class="between">
            <div class="meta">
              <Monitor :size="15" />互动演示 <span>/</span> 第
              {{ lessonIndex + 1 }} 章
            </div>
            <RouterLink
              v-if="allowsPage(selected.permission)"
              class="module"
              :to="selected.path"
              >前往{{ selected.module }}<ExternalLink :size="14"
            /></RouterLink>
          </div>
          <h2>{{ selected.title }}</h2>
          <p class="summary text-muted-foreground">{{ selected.summary }}</p>
          <LessonPlayer
            :key="selected.id"
            ref="player"
            v-model="step"
            :lesson="selected"
          />
          <section class="faq">
            <h3><CircleHelp :size="19" />常见问题</h3>
            <details
              v-for="([q, a], i) in selected.questions"
              :key="q"
              :open="expanded.includes(i)"
            >
              <summary>{{ q }}<ChevronDown :size="16" /></summary>
              <p class="text-muted-foreground">{{ a }}</p>
            </details>
          </section>
          <button
            v-if="lessons[lessonIndex + 1]"
            class="next"
            type="button"
            @click="choose(lessons[lessonIndex + 1]!)"
          >
            下一章 · {{ lessons[lessonIndex + 1]?.title }}
            <ChevronRight :size="17" />
          </button>
        </article>
      </div>
      <article class="print" data-lesson-print>
        <h1>使用教程 · {{ selected.title }}</h1>
        <p>{{ selected.summary }}</p>
        <section v-for="(item, n) in selected.steps" :key="item.title">
          <h3>{{ n + 1 }}. {{ item.title }}</h3>
          <p>{{ item.detail }}</p>
        </section>
        <h2>常见问题</h2>
        <section v-for="[q, a] in selected.questions" :key="q">
          <h3>{{ q }}</h3>
          <p>{{ a }}</p>
        </section>
      </article>
    </div>
  </StaffPage>
</template>
<style scoped>
.manual {
  container-type: inline-size;
  max-width: 1260px;
  margin: auto;
  font-size: 14px;
  --line: hsl(var(--border));
  --ink: hsl(var(--primary));
}
.top,
.between,
.nav-heading,
.mobile-menu,
.chapter,
.history,
.meta,
.module,
.next,
summary,
.faq h3 {
  display: flex;
  align-items: center;
  gap: 10px;
}
.top {
  margin-bottom: 26px;
  gap: 16px;
  flex-wrap: wrap;
}
h1,
h2,
h3,
p {
  margin: 0;
}
h1 {
  font-size: 25px;
  font-weight: 650;
  line-height: 38px;
}
h2 {
  font-size: 23px;
  line-height: 1.4;
  font-weight: 650;
}
.search {
  margin-left: auto;
  width: min(44%, 350px);
}
.top :deep(.ant-btn) {
  height: 40px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.top .theme-switch {
  width: 40px;
  justify-content: center;
  padding: 0;
}
.top :deep(.ant-input-affix-wrapper) {
  font-size: 14px;
  height: 40px;
}
.layout {
  display: grid;
  grid-template-columns: 244px minmax(0, 1fr);
  gap: 36px;
  align-items: start;
}
.directory {
  position: sticky;
  top: 20px;
  max-height: calc(100dvh - 135px);
  overflow: auto;
  scrollbar-width: thin;
  border-radius: 8px;
  border: 1px solid var(--line);
}
.links {
  padding: 20px 8px 12px;
}
.between,
summary {
  justify-content: space-between;
}
.nav-heading {
  padding: 0 11px 14px;
  font-weight: 600;
}
.nav-heading svg {
  color: var(--ink);
}
.nav-heading span {
  margin-left: auto;
  font-weight: 400;
  font-size: 13px;
}
.group-divider {
  margin: 14px 10px;
  border: 0;
  border-top: 1px solid var(--line);
}
button,
summary {
  cursor: pointer;
}
.chapter,
.history,
.mobile-menu {
  width: 100%;
  padding: 13px 12px;
  text-align: left;
  line-height: 20px;
  font-weight: 500;
  border-radius: 6px;
}
.chapter {
  gap: 7px;
  padding-inline: 9px;
  text-wrap: balance;
}
.chapter svg {
  flex: none;
}
.chapter[aria-expanded='true'] svg:last-child {
  transform: rotate(90deg);
}
.chapter svg:last-child,
.history svg:last-child,
.mobile-menu svg:last-child {
  margin-left: auto;
}
.chapter[aria-current],
.chapter:hover,
.steps button:hover,
.history:hover,
.module:hover,
.next:hover {
  background: hsl(var(--primary) / 0.08);
  color: var(--ink);
}
.steps {
  margin: 7px 0 10px 21px;
  border-left: 1px solid var(--line);
}
.steps button {
  position: relative;
  display: block;
  text-align: left;
  width: 100%;
  font-size: 13px;
  line-height: 20px;
  padding: 8px 8px 8px 20px;
  border-radius: 4px;
}
.steps [aria-current] {
  font-weight: 600;
  color: var(--ink);
}
.steps [aria-current]::before {
  content: '';
  position: absolute;
  left: -2px;
  top: 7px;
  height: 22px;
  width: 3px;
  border-radius: 3px;
  background: var(--ink);
}
.history {
  margin-top: 12px;
  border-top: 1px solid var(--line);
  border-radius: 0;
  padding-top: 18px;
  font-size: 13px;
}
article {
  min-width: 0;
  scroll-margin-top: 24px;
}
.between {
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.meta,
.module,
.next {
  color: var(--ink);
  font-size: 13px;
  font-weight: 500;
  gap: 7px;
}
.meta {
  color: #0b826b;
}
:global(.dark .manual .meta) {
  color: #57d8bb;
}
.meta span {
  opacity: 0.5;
}
.module,
.next {
  padding: 6px 9px;
  border-radius: 5px;
}
.summary,
.faq p {
  line-height: 1.85;
}
.summary {
  margin: 8px 0 20px;
}
.faq {
  margin-top: 30px;
}
.faq h3 {
  font-size: 17px;
  font-weight: 600;
  margin-bottom: 12px;
}
details {
  border-bottom: 1px solid var(--line);
}
summary {
  padding: 16px 4px;
  line-height: 1.7;
  list-style: none;
  font-weight: 500;
}
summary:hover,
details[open] summary {
  color: var(--ink);
}
summary svg {
  flex: none;
}
details[open] svg {
  transform: rotate(180deg);
}
.faq p {
  padding: 0 28px 17px 4px;
}
.next {
  margin: 20px 0 0 auto;
  font-size: 14px;
}
.results {
  padding: 24px;
  border: 1px solid var(--line);
  border-radius: 8px;
}
.results button:not(.ant-btn) {
  width: 100%;
  display: grid;
  gap: 6px;
  text-align: left;
  border-top: 1px solid var(--line);
  padding: 16px 8px;
  line-height: 1.8;
}
.results button:hover b {
  color: var(--ink);
}
.empty {
  display: grid;
  justify-items: center;
  gap: 18px;
  text-align: center;
  padding: 45px 10px;
}
.mobile-menu,
.print {
  display: none;
}
@container (width<865px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 18px;
  }
  .directory {
    position: static;
    max-height: none;
  }
  .mobile-menu {
    display: flex;
    padding: 13px 16px;
  }
  .directory:not(.open) .links {
    display: none;
  }
  .top {
    margin-bottom: 18px;
  }
  article {
    scroll-margin-top: 10px;
  }
}
@container (width<570px) {
  .top {
    gap: 12px;
  }
  h1 {
    font-size: 22px;
  }
  h2 {
    font-size: 20px;
  }
  .top .theme-switch {
    margin-left: auto;
  }
  .search {
    order: 3;
    width: 100%;
  }
  .results {
    padding: 18px;
  }
  .between {
    gap: 4px;
  }
  .module {
    padding-inline: 0;
  }
}
@media print {
  :global(
    body:has([data-lesson-print])
      :not(
        [data-lesson-print],
        [data-lesson-print] *,
        :has([data-lesson-print])
      )
  ) {
    display: none !important;
  }
  :global(body:has([data-lesson-print]) :has([data-lesson-print])) {
    display: block !important;
    position: static !important;
    width: auto !important;
    height: auto !important;
    max-height: none !important;
    padding: 0 !important;
    overflow: visible !important;
    transform: none !important;
    container-type: normal !important;
  }
  .print {
    display: block;
    color: black;
    line-height: 1.8;
  }
  .print section {
    break-inside: avoid;
    margin-block: 14px;
  }
  .print h3 {
    font-weight: 600;
  }
}
</style>
