<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';

import { computed, reactive, ref } from 'vue';

import { Monitor, RotateCw, Save, Smartphone } from '@vben/icons';

import { Button, Card, Input, Segmented, Switch, Tag, message } from 'ant-design-vue';

import { brandLogoUrl } from '#/api/core/brands';

const props = defineProps<{ brand: BrandWorkspace }>();

type ColorKey =
  | 'accent'
  | 'heading'
  | 'section'
  | 'tableHeader'
  | 'tableText'
  | 'border'
  | 'surface'
  | 'bodyText';

const defaultColors: Record<ColorKey, string> = {
  accent: '#1677ff',
  heading: '#182230',
  section: '#1677ff',
  tableHeader: '#eff6ff',
  tableText: '#1f2937',
  border: '#dbe4f0',
  surface: '#ffffff',
  bodyText: '#536273',
};

const colors = reactive({ ...defaultColors });
const previewMode = ref<'desktop' | 'mobile'>('desktop');
const useGenericTemplate = ref(true);
const logoUrl = computed(() =>
  props.brand.draft_logo_file_id
    ? brandLogoUrl(props.brand.id, props.brand.draft_logo_file_id)
    : '',
);
const brandName = computed(
  () => props.brand.public_name || props.brand.internal_name || '品牌名称',
);
const colorFields: { key: ColorKey; label: string; hint: string }[] = [
  { key: 'accent', label: '品牌主色', hint: '用于语言入口、按钮和强调状态' },
  { key: 'heading', label: '页面标题', hint: '用于页面主标题和品牌信息' },
  { key: 'section', label: '区域标题与序号', hint: '用于分区蓝条、序号和目录高亮' },
  { key: 'tableHeader', label: '表头背景', hint: '用于信息表格的表头区域' },
  { key: 'tableText', label: '表头文字', hint: '用于表格字段名和重点文字' },
  { key: 'border', label: '边框与分隔线', hint: '用于表格边框和内容分隔' },
  { key: 'surface', label: '卡片背景', hint: '用于内容卡片背景' },
  { key: 'bodyText', label: '正文文字', hint: '用于字段值和辅助说明' },
];

function resetColors() {
  Object.assign(colors, defaultColors);
  message.info('已恢复通用模板默认颜色');
}

function saveStyle() {
  message.success('样式配置已保存到本地预览状态');
}
</script>

<template>
  <div class="generic-style-editor min-h-0 flex-1 overflow-y-auto">
    <div class="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="m-0 text-lg font-semibold">通用扫码页样式</h2>
          <Tag color="blue">新增品牌默认模板</Tag>
        </div>
        <p class="mt-1 text-sm text-muted-foreground">
          固定页面结构和组件形状，仅配置品牌标识与主要颜色区域。现有定制品牌不受影响。
        </p>
      </div>
      <div class="flex items-center gap-2 rounded-lg border border-border px-3 py-2">
        <span class="text-sm text-muted-foreground">新品牌使用通用模板</span>
        <Switch v-model:checked="useGenericTemplate" />
      </div>
    </div>

    <div class="generic-style-layout grid min-w-0 gap-4">
      <Card class="style-controls min-w-0" size="small" title="品牌样式配置">
        <div class="mb-4 rounded-lg bg-muted/40 px-3 py-2.5 text-sm text-muted-foreground">
          <div class="font-medium text-foreground">{{ brandName }}</div>
          <div class="mt-1">以下配置只影响通用模板，不会修改已发布页面。</div>
        </div>
        <div class="space-y-3">
          <div v-for="field in colorFields" :key="field.key" class="color-field">
            <div class="min-w-0 flex-1">
              <div class="text-sm font-medium">{{ field.label }}</div>
              <div class="mt-0.5 text-xs text-muted-foreground">{{ field.hint }}</div>
            </div>
            <div class="color-input-wrap">
              <input v-model="colors[field.key]" class="color-picker" type="color" :aria-label="field.label" />
              <Input v-model:value="colors[field.key]" size="small" class="color-text" :maxlength="7" />
            </div>
          </div>
        </div>
        <div class="mt-5 flex flex-wrap gap-2 border-t border-border pt-4">
          <Button @click="resetColors">
            <template #icon><RotateCw class="size-4" aria-hidden="true" /></template>
            恢复默认颜色
          </Button>
          <Button type="primary" @click="saveStyle">
            <template #icon><Save class="size-4" aria-hidden="true" /></template>
            保存样式
          </Button>
        </div>
      </Card>

      <Card class="style-preview min-w-0" size="small" title="实时扫码页预览">
        <template #extra>
          <Segmented v-model:value="previewMode" size="small" :options="[
            { label: '桌面', value: 'desktop' },
            { label: '手机', value: 'mobile' },
          ]">
            <template #label="{ value }">
              <Monitor v-if="value === 'desktop'" class="mr-1 inline size-3.5" aria-hidden="true" />
              <Smartphone v-else class="mr-1 inline size-3.5" aria-hidden="true" />
              {{ value === 'desktop' ? '桌面' : '手机' }}
            </template>
          </Segmented>
        </template>
        <div class="preview-stage" :class="{ 'preview-stage-mobile': previewMode === 'mobile' }">
          <div
            class="generic-page"
            :style="{
              '--page-accent': colors.accent,
              '--page-heading': colors.heading,
              '--page-section': colors.section,
              '--page-table-header': colors.tableHeader,
              '--page-table-text': colors.tableText,
              '--page-border': colors.border,
              '--page-surface': colors.surface,
              '--page-body-text': colors.bodyText,
            }"
          >
            <header class="generic-hero">
              <div class="hero-topline">
                <div class="brand-lockup">
                  <div class="brand-logo">
                    <img v-if="logoUrl" :src="logoUrl" :alt="brandName" />
                    <span v-else>{{ brandName.slice(0, 1).toUpperCase() }}</span>
                  </div>
                  <div class="brand-name">{{ brandName }}</div>
                </div>
                <div class="language-select">English <span>⌄</span></div>
              </div>
              <div class="eyebrow">BATTERY PRODUCT PASSPORT</div>
              <h1>W1229S</h1>
              <p>Reliable power for everyday mobility. Scan this page to view the product identity, key performance data, compliance information and supporting documents.</p>
              <div class="hero-tags">
                <span>Lithium-ion battery</span><span>Model W1229S</span><span>Updated 2026-12</span>
              </div>
            </header>
            <div class="generic-body">
              <aside class="generic-sidebar">
                <div class="sidebar-caption">PRODUCT GUIDE</div>
                <div class="sidebar-title">Battery<br />information</div>
                <div class="sidebar-item active"><span>01</span> Overview</div>
                <div class="sidebar-item"><span>02</span> Basic information</div>
                <div class="sidebar-item"><span>03</span> Manufacturer</div>
                <div class="sidebar-item"><span>04</span> Electrical performance</div>
                <div class="sidebar-item"><span>05</span> Materials &amp; composition</div>
                <div class="sidebar-item"><span>06</span> Compliance &amp; traceability</div>
                <div class="sidebar-item"><span>07</span> Documents &amp; attachments</div>
                <div class="sidebar-brand-note"><strong>{{ brandName }} · W1229S</strong><span>本页采用通用扫码页模板，品牌颜色与 Logo 可由品牌管理员配置。</span></div>
              </aside>
              <main class="generic-content">
                <section class="info-section">
                  <div class="section-heading"><div><strong>Basic information</strong><small>Core identity and classification of this battery product.</small></div><em>01 / 07</em></div>
                  <div class="info-table">
                    <div class="table-row"><span>Product name<small>VEGER Rechargeable Battery</small></span><span>Battery category<small>Portable battery</small></span></div>
                    <div class="table-row"><span>Model<small>W1229S</small></span><span>Battery chemistry<small>Li-ion</small></span></div>
                  </div>
                </section>
                <section class="info-section">
                  <div class="section-heading"><div><strong>Manufacturer</strong><small>Manufacturer and responsible party information.</small></div><em>02 / 07</em></div>
                  <div class="info-table">
                    <div class="table-row"><span>Manufacturer<small>Veger Power Technology Co., Ltd.</small></span><span>Place of factory<small>Shenzhen, Guangdong, China</small></span></div>
                    <div class="table-row"><span>Factory address<small>Building 8, Bao'an District</small></span><span>Official website<small>support.vegerpower.com</small></span></div>
                  </div>
                </section>
                <section class="info-section compact-section">
                  <div class="section-heading"><div><strong>Electrical performance</strong><small>Rated electrical specifications for this model.</small></div><em>03 / 07</em></div>
                  <div class="spec-grid"><div><small>Rated voltage</small><b>3.7 V</b></div><div><small>Rated capacity</small><b>5,000 mAh</b></div><div><small>Energy</small><b>18.5 Wh</b></div></div>
                </section>
              </main>
            </div>
          </div>
        </div>
      </Card>
    </div>
  </div>
</template>

<style scoped>
.generic-style-layout {
  grid-template-columns: minmax(290px, 360px) minmax(0, 1fr);
}

.style-controls,
.style-preview {
  min-height: 0;
}

.color-field {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid hsl(var(--border));
}

.color-input-wrap {
  display: flex;
  width: 132px;
  flex-shrink: 0;
  align-items: center;
  gap: 6px;
}

.color-picker {
  width: 28px;
  height: 28px;
  padding: 0;
  cursor: pointer;
  border: 0;
  background: transparent;
}

.color-text {
  width: 98px;
}

.preview-stage {
  display: flex;
  min-height: 560px;
  align-items: flex-start;
  justify-content: center;
  overflow: auto;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: #f5f7fa;
  padding: 18px;
}

.preview-stage-mobile {
  padding: 18px 12px;
}

.generic-page {
  width: 100%;
  max-width: 980px;
  background: #f4f7fb;
  color: var(--page-body-text);
  font-family: Inter, ui-sans-serif, system-ui, sans-serif;
}

.preview-stage-mobile .generic-page {
  width: 390px;
  flex-shrink: 0;
}

.generic-hero {
  margin-bottom: 18px;
  border: 1px solid var(--page-border);
  border-radius: 12px;
  background: var(--page-surface);
  padding: 30px 34px;
  box-shadow: 0 10px 26px rgb(15 23 42 / 5%);
}

.brand-lockup,
.section-heading,
.table-row,
.sidebar-item,
.spec-grid {
  display: flex;
  align-items: center;
}

.brand-lockup {
  gap: 10px;
}

.hero-topline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 28px;
}

.brand-logo {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  overflow: hidden;
  border-radius: 8px;
  background: var(--page-accent);
  color: #fff;
  font-size: 16px;
  font-weight: 700;
}

.brand-logo img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #fff;
}

.brand-name {
  margin-top: 2px;
  color: var(--page-body-text);
  font-size: 11px;
}

.language-select {
  border: 1px solid var(--page-border);
  border-radius: 6px;
  padding: 6px 9px;
  color: var(--page-heading);
  font-size: 11px;
  white-space: nowrap;
}

.language-select span {
  margin-left: 4px;
  color: var(--page-accent);
  font-size: 14px;
}

.eyebrow {
  color: var(--page-accent);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.generic-hero h1 {
  margin: 6px 0 10px;
  color: var(--page-heading);
  font-size: 32px;
  line-height: 1.15;
}

.generic-hero p {
  max-width: 640px;
  margin: 0;
  color: var(--page-body-text);
  font-size: 12px;
  line-height: 1.8;
}

.hero-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 20px;
}

.hero-tags span {
  border: 1px solid color-mix(in srgb, var(--page-accent) 18%, var(--page-border));
  border-radius: 999px;
  background: color-mix(in srgb, var(--page-accent) 8%, var(--page-surface));
  padding: 6px 11px;
  color: var(--page-accent);
  font-size: 10px;
  font-weight: 600;
}

.generic-body {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr);
  align-items: start;
  gap: 20px;
}

.generic-sidebar {
  position: sticky;
  top: 12px;
  border: 1px solid var(--page-border);
  border-radius: 12px;
  background: var(--page-surface);
  padding: 20px 12px;
  box-shadow: 0 8px 22px rgb(15 23 42 / 5%);
}

.sidebar-caption {
  margin: 0 10px 12px;
  color: var(--page-body-text);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.sidebar-title {
  margin: 0 10px 20px;
  color: var(--page-heading);
  font-size: 16px;
  font-weight: 700;
  line-height: 1.45;
}

.sidebar-item {
  gap: 8px;
  margin-bottom: 5px;
  border-radius: 6px;
  padding: 9px 10px;
  color: var(--page-body-text);
  font-size: 11px;
}

.sidebar-item span {
  width: 20px;
  color: var(--page-accent);
  font-size: 10px;
  font-weight: 700;
}

.sidebar-item.active {
  background: var(--page-accent);
  color: #fff;
}

.sidebar-item.active span {
  color: #fff;
}

.sidebar-brand-note {
  display: grid;
  gap: 6px;
  margin: 20px 10px 0;
  border: 1px solid var(--page-border);
  border-radius: 8px;
  background: color-mix(in srgb, var(--page-accent) 4%, var(--page-surface));
  padding: 10px;
  font-size: 10px;
  line-height: 1.55;
}

.sidebar-brand-note strong {
  color: var(--page-heading);
  font-size: 10px;
}

.sidebar-brand-note span {
  color: var(--page-body-text);
}

.generic-content {
  min-width: 0;
  display: grid;
  gap: 18px;
}

.info-section {
  margin-bottom: 0;
  border: 1px solid var(--page-border);
  border-radius: 12px;
  background: var(--page-surface);
  padding: 22px 24px;
  box-shadow: 0 8px 22px rgb(15 23 42 / 4%);
}

.section-heading {
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.section-heading strong {
  display: block;
  color: var(--page-heading);
  font-size: 16px;
}

.section-heading small {
  display: block;
  margin-top: 5px;
  color: var(--page-body-text);
  font-size: 10px;
  font-weight: 400;
}

.section-heading em {
  color: var(--page-accent);
  font-size: 10px;
  font-style: normal;
  font-weight: 700;
  white-space: nowrap;
}

.info-table {
  overflow: hidden;
  border: 1px solid var(--page-border);
  border-radius: 7px;
}

.table-row {
  min-height: 34px;
  border-bottom: 1px solid var(--page-border);
  color: var(--page-body-text);
  font-size: 11px;
}

.table-row:last-child {
  border-bottom: 0;
}

.table-row span {
  width: 50%;
  padding: 8px 12px;
  color: var(--page-body-text);
}

.table-row span + span {
  border-left: 1px solid var(--page-border);
}

.table-row span small {
  display: block;
  margin-top: 5px;
  color: var(--page-table-text);
  font-size: 11px;
  font-weight: 700;
}

.compact-section {
  margin-bottom: 0;
}

.spec-grid {
  gap: 8px;
}

.spec-grid > div {
  min-width: 0;
  flex: 1;
  border: 1px solid var(--page-border);
  border-radius: 7px;
  padding: 10px;
}

.spec-grid small,
.spec-grid b {
  display: block;
}

.spec-grid small {
  color: var(--page-body-text);
  font-size: 10px;
}

.spec-grid b {
  margin-top: 4px;
  color: var(--page-heading);
  font-size: 12px;
}

@container brand-template (max-width: 699px) {
  .generic-style-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 800px) {
  .generic-style-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .generic-body {
    grid-template-columns: minmax(0, 1fr);
  }

  .generic-sidebar {
    position: static;
  }
}
</style>
