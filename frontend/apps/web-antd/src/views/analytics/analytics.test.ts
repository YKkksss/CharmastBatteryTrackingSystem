import type { VisitItem } from '#/api/core/analytics';

import { createApp, h, nextTick, shallowRef } from 'vue';

import { expect, it, vi } from 'vitest';

import {
  defaultRange,
  publicVisitUrl,
  rangeDays,
  selectedRange,
  shiftDate,
  statisticsTime,
  validRange,
} from './statistics-format';
import Trend from './trend.vue';

const render = vi.hoisted(() => vi.fn());
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('@vben/preferences', () => ({
  preferences: { app: { locale: 'zh-CN' } },
}));
vi.mock('@vben/plugins/echarts', () => ({
  EchartsUI: { render: () => h('div') },
  useEcharts: (chart: { value?: unknown }) => ({
    renderEcharts(options: unknown) {
      if (chart.value) render(options);
    },
  }),
}));

function point(day: number, pv: null | number): VisitItem {
  return {
    coverage: pv === null ? 'not_collected' : 'complete',
    key: shiftDate('2026-01-01', day),
    label: null,
    pv,
    uv: pv === null ? null : Math.min(1, pv),
    uv_available: pv !== null,
  };
}

it('首次挂载即绘制单日数据，长区间保留孤立点，不跨越未采集日期连线', async () => {
  const points = shallowRef([point(0, 7)]);
  const app = createApp({ render: () => h(Trend, { points: points.value }) });
  app.mount(document.createElement('div'));
  try {
    expect(render).toHaveBeenCalledTimes(1);
    const initial = render.mock.calls[0]![0];
    expect(initial.series[0].data[0].value).toBe(7);
    expect(initial.series[0].label.show).toBe(true);
    expect(initial.xAxis.boundaryGap).toBe(true);
    points.value = Array.from({ length: 365 }, (_, day) =>
      point(day, day === 364 ? 7 : null),
    );
    await nextTick();
    const yearly = render.mock.calls.at(-1)![0].series[0];
    expect(yearly.data[0]).toBe('-');
    expect(yearly.data[364].symbolSize).toBeGreaterThan(0);
    expect(yearly.label.show).toBe(true);
    points.value = [point(0, 0), point(1, 4), point(2, null), point(3, 2)];
    await nextTick();
    const series = render.mock.calls.at(-1)![0].series[0];
    expect(series.type).toBe('line');
    expect(series.connectNulls).toBe(false);
    expect(series.data[0].value).toBe(0);
    expect(series.data[2]).toBe('-');
    expect(series.label.show).toBe(false);
  } finally {
    app.unmount();
  }
});

it('以北京时间为准，快捷日期包含当天，自定义范围最多 366 天', () => {
  vi.useFakeTimers();
  try {
    vi.setSystemTime(new Date('2026-12-31T16:00:03Z'));
    expect(statisticsTime(new Date().toISOString())).toBe(
      '2027-01-01 00:00:03',
    );
    expect(defaultRange(1)).toEqual(['2027-01-01', '2027-01-01']);
    expect(defaultRange(7)).toEqual(['2026-12-26', '2027-01-01']);
    expect(defaultRange(365)).toEqual(['2026-01-02', '2027-01-01']);
    for (const days of rangeDays)
      expect(selectedRange(defaultRange(days))).toBe(days);
    expect(selectedRange(['2026-12-31', '2026-12-31'])).toBe('custom');
    expect(validRange('2026-01-01', '2027-01-01')).toBe(true);
    expect(validRange('2026-01-01', '2027-01-02')).toBe(false);
    expect(validRange('2026-02-29', '2026-03-01')).toBe(false);
  } finally {
    vi.useRealTimers();
  }
});

it('访问链接仅保留允许的 HTTPS 地址和公开参数', () => {
  const url = 'https://example.com/batch?qr=1&source=qr&lang=es';
  expect(publicVisitUrl(url + '&token=a&token=b#extra')).toBe(url);
  expect(publicVisitUrl('https://user:key@example.com/a')).toBe('');
  expect(publicVisitUrl('http://example.com/a')).toBe('');
  expect(publicVisitUrl('javascript:void(0)')).toBe('');
  expect(publicVisitUrl('')).toBe('');
});
