<script lang="ts" setup>
import type { ECOption } from '@vben/plugins/echarts';

import type { VisitItem } from '#/api/core/analytics';

import { computed, ref, watch } from 'vue';

import { EchartsUI, useEcharts } from '@vben/plugins/echarts';

import { $t } from '#/locales';

const props = defineProps<{ points: VisitItem[] }>();
const chart = ref<InstanceType<typeof EchartsUI>>();
const { renderEcharts } = useEcharts(chart);
const options = computed<ECOption>(() => ({
  color: ['#1677ff', '#14836e'],
  grid: { bottom: 36, left: 52, right: 24, top: 24 },
  tooltip: { trigger: 'axis' },
  xAxis: {
    axisLabel: { formatter: (label: string) => label.slice(5) },
    boundaryGap: false,
    data: props.points.map((point) => point.key ?? ''),
    type: 'category',
  },
  yAxis: { minInterval: 1, type: 'value' },
  series: [
    {
      areaStyle: { opacity: 0.12 },
      connectNulls: false,
      data: props.points.map((point) => ({
        value: point.pv ?? undefined,
        symbol: point.coverage === 'partial' ? 'emptyDiamond' : 'emptyCircle',
      })),
      name: 'PV',
      showSymbol: props.points.length < 60,
      type: 'line',
    },
    {
      connectNulls: false,
      data: props.points.map((point) => ({
        value: point.uv ?? undefined,
        symbol: point.coverage === 'partial' ? 'emptyDiamond' : 'emptyCircle',
      })),
      name: $t('analytics.uv'),
      showSymbol: props.points.length < 60,
      type: 'line',
    },
  ],
}));
watch(options, (next) => void renderEcharts(next), {
  flush: 'post',
  immediate: true,
});
</script>

<template>
  <EchartsUI
    ref="chart"
    :aria-label="$t('analytics.trend')"
    height="250px"
    role="img"
  />
</template>
