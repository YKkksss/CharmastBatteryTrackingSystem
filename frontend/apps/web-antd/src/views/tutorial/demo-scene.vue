<script setup lang="ts">
import type { Step } from './lessons';
import { computed, ref, useTemplateRef, watch } from 'vue';
import { ChevronDown, CircleCheckBig, MousePointer2, Plus, QrCode, Search, X } from '@vben/icons';
import { useResizeObserver } from '@vueuse/core';

const props = defineProps<{ step: Step; progress: number }>();
const stage = useTemplateRef<HTMLElement>('stage');
const aim = ref({ left: '50%', top: '70%' });
const target = computed(() => props.step.focus);
const copied = computed(() => ['version', 'generate'].includes(target.value));
const modal = computed(() => ['create', 'copy'].includes(props.step.scene));
const added = computed(() => ['draft', 'open', 'live'].includes(target.value));
const models = computed(() =>
  target.value === 'add' ? ['CM-098', 'CM-097', 'CM-096'] : ['CM-100', 'CM-098', 'CM-097'],
);
function typed(text: string, key: string) {
  return target.value === key && props.progress > 0
    ? text.slice(0, Math.max(0, Math.floor((props.progress - 0.12) * text.length * 4)))
    : text;
}
function locate() {
  const el = stage.value;
  const hit = el?.querySelector<HTMLElement>('.hit');
  if (!el || !hit) return;
  const rect = hit.getBoundingClientRect();
  const box = el.getBoundingClientRect();
  aim.value = {
    left: Math.round(rect.right - box.left - 14) + 'px',
    top: Math.round(rect.bottom - box.top - 7) + 'px',
  };
}
watch(() => props.step, locate, { flush: 'post' });
useResizeObserver(stage, locate);
</script>
<template>
  <div ref="stage" class="stage" aria-hidden="true">
    <div class="desk" :class="{ dim: modal, drawer: (step.scene === 'codes' && !['open', 'live'].includes(target)) || step.scene === 'copy' }">
      <template v-if="step.scene === 'models' || step.scene === 'create'">
        <div class="row heading">
          <strong>型号管理</strong
          ><span class="action" :class="{ hit: target === 'add' }"
            ><Plus :size="15" />新建型号</span
          >
        </div>
        <div class="filter">
          <span class="input">全部品牌 <ChevronDown :size="14" /></span
          ><span class="input"><Search :size="14" /> 搜索型号</span>
        </div>
        <div class="line labels">
          <span>品牌</span><span>品牌型号</span><span class="optional">状态</span><span>操作</span>
        </div>
        <div v-for="model in models" :key="model" class="line">
          <span>Charmast</span
          ><span :class="{ hit: model === 'CM-100' && target === 'created' }">{{ model }}</span>
          <span class="optional success">在用</span
          ><span class="link" :class="{ hit: model === 'CM-100' && target === 'edit' }">编辑</span>
        </div>
      </template>
      <template v-else-if="step.scene === 'codes' || step.scene === 'copy'">
        <div class="row heading">
          <strong>{{ target === 'open' || target === 'live' ? '链接与二维码' : '编辑型号' }}</strong
          ><span>CM-100</span>
        </div>
        <div class="row">
          <b class="link">二维码管理</b
          ><span class="action" :class="{ hit: target === 'add' }"
            ><Plus :size="15" />新建二维码</span
          >
        </div>
        <div class="line labels">
          <span>二维码标识</span><span>扫码页状态</span><span class="optional">二维码</span
          ><span>操作</span>
        </div>
        <div v-if="added" class="line">
          <span>第二批次</span
          ><span
            :class="{ hit: target === 'draft' || target === 'live', success: target === 'live' }"
            >{{ target === 'live' ? '已发布' : '草稿' }}</span
          ><QrCode class="optional" :size="23" /><span
            class="link"
            :class="{ hit: target === 'open' }"
            >编辑</span
          >
        </div>
        <div class="line">
          <span>第一批次</span><span class="success">已发布</span
          ><QrCode class="optional" :size="23" /><span class="link">编辑</span>
        </div>
      </template>
      <template v-else-if="step.scene === 'edit'">
        <div class="row heading"><strong>编辑扫码页</strong><span>第二批次</span></div>
        <div class="row"><b>01 基础信息</b><span>资料语言 · 英语</span></div>
        <div class="field">
          电池名称<span class="input" :class="{ hit: target === 'title' }">{{
            typed('Rechargeable Li-ion Battery', 'title')
          }}</span>
        </div>
        <div class="row">
          <span class="success"><CircleCheckBig :size="14" /> 显示</span><span>CM-100</span>
        </div>
        <div class="foot">
          <span class="input" :class="{ hit: target === 'save' }">保存草稿</span
          ><span class="action" :class="{ hit: target === 'submit' }">提交申请</span>
        </div>
      </template>
      <template v-else-if="step.scene === 'translate'">
        <div class="row heading"><strong>多语言翻译</strong><span>原文 · 英语</span></div>
        <div class="row labels"><b>语言</b><b>进度</b><b>操作</b></div>
        <div class="row">
          <span>法语</span><span class="success">100%</span><span class="link">重新翻译</span>
        </div>
        <div class="row"><span>德语</span><span>0%</span><span class="action hit">翻译</span></div>
      </template>
      <template v-else-if="step.scene === 'preview'">
        <div class="row heading">
          <strong>扫码页预览</strong><span class="input hit">德语 <ChevronDown :size="14" /></span>
        </div>
        <div class="preview">
          <b>Charmast</b><strong>CM-100</strong>Wiederaufladbarer Lithium-Ionen-Akku
          <hr />
          01 &nbsp; Grundinformationen
        </div>
      </template>
      <template v-else>
        <div class="row heading"><strong>审核中心</strong><span>管理员</span></div>
        <div class="row"><b>CM-100 · 第二批次</b><span class="link">待审批</span></div>
        <div class="field">电池名称 · 送审值<span>Rechargeable Li-ion Battery</span></div>
        <div class="foot">
          <span class="input">退回修改</span><span class="action hit">审批通过</span>
        </div>
      </template>
    </div>
    <div v-if="modal" class="dialog">
      <div class="row heading">
        <strong>{{ step.scene === 'create' ? '新建型号' : '新建二维码' }}</strong
        ><X :size="16" />
      </div>
      <template v-if="step.scene === 'create'">
        <div class="field">
          品牌<span class="input" :class="{ hit: target === 'brand' }"
            >Charmast<ChevronDown :size="14"
          /></span>
        </div>
        <div class="field">工厂型号<span class="input muted">选填</span></div>
        <div class="field">
          品牌型号<span class="input" :class="{ hit: target === 'model' }">{{
            target === 'brand' ? '' : typed('CM-100', 'model')
          }}</span>
        </div>
      </template>
      <template v-else>
        <div class="field">
          二维码标识<span class="input" :class="{ hit: target === 'name' }">{{
            typed('第二批次', 'name')
          }}</span>
        </div>
        <div class="field">
          扫码页数据来源<span class="input" :class="{ hit: target === 'source' }"
            >{{ target === 'name' ? '品牌默认模板' : '复用已有扫码页' }}<ChevronDown :size="14"
          /></span>
        </div>
        <div v-if="target !== 'name'" class="field">
          复用来源<span class="input"
            >{{ copied ? '第一批次' : '选择已有二维码标识' }}<ChevronDown :size="14"
          /></span>
        </div>
        <div v-if="copied" class="field">
          复用版本<span class="input" :class="{ hit: target === 'version' }"
            >当前生效版<ChevronDown :size="14"
          /></span>
        </div>
      </template>
      <div class="foot">
        <span>取消</span
        ><span class="action" :class="{ hit: ['save', 'generate'].includes(target) }">{{
          step.scene === 'create' ? '保存型号' : '生成二维码'
        }}</span>
      </div>
    </div>
    <div class="pointer" :style="aim">
      <span :class="{ pulse: progress >= 0.13 && progress < 0.24 }"></span
      ><MousePointer2 :size="25" fill="#172947" stroke="white" />
    </div>
  </div>
</template>
<style scoped>
.stage {
  --canvas: #edf3fa;
  --dot: #cddbed;
  --link: #195ecb;
  --ok: #087a59;
  --ok-bg: #e6f7ef;
  container-type: inline-size;
  position: relative;
  isolation: isolate;
  display: grid;
  place-items: center;
  min-height: 362px;
  height: 100%;
  padding: 24px 0;
  background-color: var(--canvas);
  background-image: radial-gradient(var(--dot) 0.85px, transparent 1px);
  background-size: 16px 16px;
  color: hsl(var(--foreground));
  font-size: 13px;
  line-height: 1.5;
  user-select: none;
  pointer-events: none;
}
.dark .stage {
  --canvas: #171c24;
  --dot: #344152;
  --link: #8bbaff;
  --ok: #71e1bf;
  --ok-bg: #173d35;
}
.desk,
.dialog {
  width: min(86%, 720px);
  background: hsl(var(--card));
  box-shadow:
    0 8px 24px #1e41631a,
    0 1px 4px #1e416316;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  padding: 20px 24px;
  display: grid;
  align-content: start;
  gap: 0;
}
.desk {
  min-height: 268px;
}
.dim {
  opacity: 0.45;
}
.dialog {
  position: absolute;
  width: min(78%, 470px);
  box-shadow: 0 12px 36px #15376530;
}
.row,
.foot,
.filter,
.action,
.input,
.success,
.line,
.field {
  display: flex;
  gap: 10px;
  align-items: center;
}
.row,
.input {
  justify-content: space-between;
}
.row,
.line {
  min-height: 42px;
}
.heading {
  margin-bottom: 10px;
  min-height: 30px;
  color: hsl(var(--muted-foreground));
}
strong {
  font-size: 17px;
  color: hsl(var(--foreground));
}
.action,
.input {
  min-height: 32px;
  padding: 5px 12px;
  border-radius: 5px;
}
.action {
  background: #2164de;
  color: white;
  gap: 5px;
}
.input {
  border: 1px solid hsl(var(--border));
  background: hsl(var(--card));
  min-width: 0;
}
.filter {
  color: hsl(var(--muted-foreground));
  margin: 4px 0 18px;
}
.filter span:last-child {
  flex: 1;
  justify-content: start;
}
.line {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr 56px;
  justify-items: start;
  border-bottom: 1px solid hsl(var(--border));
}
.line,
.labels {
  padding: 0 14px;
}
.labels {
  background: hsl(var(--muted));
  color: hsl(var(--muted-foreground));
  min-height: 35px;
  font-weight: 500;
}
.success {
  color: var(--ok);
  gap: 5px;
}
.link {
  color: var(--link);
}
.line .success {
  background: var(--ok-bg);
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 12px;
}
.field {
  margin: 7px 0;
  display: grid;
  grid-template-columns: 100px minmax(0, 1fr);
}
.muted {
  color: hsl(var(--muted-foreground));
}
.foot {
  justify-content: flex-end;
  gap: 20px;
  border-top: 1px solid hsl(var(--border));
  margin-top: 13px;
  padding-top: 14px;
}
.preview {
  display: grid;
  gap: 12px;
  padding: 18px;
  background: hsl(var(--muted));
  border-left: 3px solid #149b85;
  overflow-wrap: anywhere;
}
.hit {
  outline: 2px solid #3679f4;
  outline-offset: 3px;
  box-shadow: 0 0 0 9px #296fea20;
  border-radius: 4px;
}
.pointer {
  position: absolute;
  transition:
    top 0.52s ease,
    left 0.52s ease;
  filter: drop-shadow(0 2px 3px #10295345);
  transform: translate(-4px, -4px);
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
  transition:
    transform 0.35s,
    opacity 0.25s;
}
.pointer .pulse {
  transform: scale(1);
  opacity: 1;
}
.drawer {
  justify-self: end;
  margin-right: 4%;
  border-left: 3px solid hsl(var(--primary) / 40%);
}
@media (prefers-reduced-motion: no-preference) {
  .drawer {
    animation: reveal-drawer .28s ease-out;
  }
  .dialog {
    animation: reveal-form .22s ease-out;
  }
}
@keyframes reveal-drawer {
  from { clip-path: inset(0 0 0 100%); }
  to { clip-path: inset(0); }
}
@keyframes reveal-form {
  from { opacity: 0; }
  to { opacity: 1; }
}
@container (width < 540px) {
  .desk,
  .dialog {
    width: 92%;
    padding: 16px 14px;
    font-size: 12px;
  }
  .dialog {
    width: 86%;
  }
  .optional {
    display: none;
  }
  .line {
    grid-template-columns: 1fr 1fr 36px;
    padding: 0 4px;
    gap: 4px;
  }
  .action,
  .input {
    padding: 5px 7px;
    gap: 4px;
  }
  .field {
    grid-template-columns: 88px minmax(0, 1fr);
    gap: 4px;
  }
  strong {
    font-size: 15px;
  }
}
@container (width < 310px) {
  .dialog { width: 94%; padding-inline: 10px; }
  .dialog .input { padding-inline: 4px; }
}
@media (prefers-reduced-motion: reduce) {
  .pointer,
  .pointer span {
    transition: none;
  }
}
</style>
