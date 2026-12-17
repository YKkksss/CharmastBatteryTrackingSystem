<script lang="ts" setup>
import type { ECOption } from '@vben/plugins/echarts';

import type { VisitItem } from '#/api/core/analytics';

import { computed, onMounted, ref, watch } from 'vue';

import { EchartsUI, useEcharts } from '@vben/plugins/echarts';

import { $t } from '#/locales';

const props = defineProps<{ points: VisitItem[] }>();
const chart = ref<InstanceType<typeof EchartsUI>>();
const { renderEcharts } = useEcharts(chart);

function seriesData(metric: 'pv' | 'uv') {
  return props.points.map((point, index, points) => {
    const value = point[metric];
    if (value === null) return '-';
    const isolated =
      points[index - 1]?.[metric] == null &&
      points[index + 1]?.[metric] == null;
    const visible = isolated || points.length <= 31;
    return {
      value,
      symbol: metric === 'pv' ? 'circle' : 'diamond',
      symbolSize: visible ? (metric === 'pv' ? 10 : 6) : 0,
    };
  });
}

const options = computed<ECOption>(() => ({
  color: ['#1677ff', '#14836e'],
  grid: { bottom: 32, left: 50, right: 36, top: 42 },
  tooltip: { confine: true, trigger: 'axis' },
  xAxis: {
    axisLabel: {
      formatter: (label: string) => label.slice(5),
      hideOverlap: true,
      showMaxLabel: true,
    },
    boundaryGap: props.points.length === 1,
    data: props.points.map((point) => point.key ?? ''),
    type: 'category',
  },
  yAxis: { min: 0, minInterval: 1, type: 'value' },
  series: [
    {
      areaStyle: { opacity: 0.08 },
      connectNulls: false,
      data: seriesData('pv'),
      label: {
        show: props.points.filter((point) => point.pv !== null).length === 1,
        formatter: '{c} PV',
        position: 'top',
        fontWeight: 'bold',
      },
      lineStyle: { width: 3 },
      name: 'PV',
      showAllSymbol: true,
      type: 'line',
    },
    {
      connectNulls: false,
      data: seriesData('uv'),
      lineStyle: { type: 'dashed' },
      name: $t('analytics.uv'),
      showAllSymbol: true,
      type: 'line',
    },
  ],
}));
onMounted(() => void renderEcharts(options.value));
watch(options, (next) => void renderEcharts(next), {
  flush: 'post',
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
