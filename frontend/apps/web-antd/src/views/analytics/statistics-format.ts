import type { Dimension, VisitSettings } from '#/api/core/analytics';

import { computed } from 'vue';

import { preferences } from '@vben/preferences';

import dayjs from 'dayjs';

import { $t } from '#/locales';

const timeZone = 'Asia/Shanghai';
const dateFormat = 'YYYY-MM-DD';
const todayInShanghai = new Intl.DateTimeFormat('sv-SE', { timeZone });
const dateTime = new Intl.DateTimeFormat('sv-SE', {
  dateStyle: 'short',
  timeStyle: 'medium',
  timeZone,
});
const regionNames = computed(
  () => new Intl.DisplayNames(preferences.app.locale, { type: 'region' }),
);

export function regionLabel(code: string) {
  if (code === 'unknown') return $t('analytics.unknown');
  if (!/^[A-Z]{2}$/.test(code)) return code;
  const name = regionNames.value.of(code);
  return name && name !== code ? `${name} (${code})` : code;
}

const browserNames: Record<string, string> = {
  chrome: 'Chrome',
  edge: 'Edge',
  firefox: 'Firefox',
  opera: 'Opera',
  safari: 'Safari',
  samsung: 'Samsung Internet',
  wechat: 'WeChat',
};

export function dimensionLabel(kind: Dimension, value: string) {
  if (!value || value === 'unknown') return $t('analytics.unknown');
  if (kind === 'region') return regionLabel(value);
  if (kind === 'browser') {
    if (value === 'other') return $t('analytics.other');
    return browserNames[value] ?? value;
  }
  if (kind === 'device' && ['desktop', 'mobile', 'tablet'].includes(value))
    return $t('analytics.devices.' + value);
  return value;
}

export function collectionStatus(settings: VisitSettings) {
  if (!settings.ready) return 'unconfigured';
  if (settings.collecting && settings.enabled) return 'collecting';
  if (settings.collecting) return 'pausing';
  if (settings.enabled) return 'pending';
  return settings.enabled_at ? 'paused' : 'disabled';
}

export function statisticsTime(value?: null | string) {
  return value ? dateTime.format(new Date(value)) : '';
}

export function shiftDate(value: string, days: number) {
  return dayjs(value).add(days, 'day').format(dateFormat);
}

export const rangeDays = [1, 7, 14, 30, 90, 365];

export function defaultRange(days = 30): [string, string] {
  const today = todayInShanghai.format(new Date());
  return [shiftDate(today, 1 - days), today];
}

export function selectedRange([start, end]: [string, string]) {
  if (end !== todayInShanghai.format(new Date())) return 'custom';
  return (
    rangeDays.find((days) => shiftDate(end, 1 - days) === start) ?? 'custom'
  );
}

export function publicVisitUrl(value: string) {
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password) return '';
    url.hash = '';
    for (const key of [...url.searchParams.keys()]) {
      if (!['lang', 'qr', 'source'].includes(key)) url.searchParams.delete(key);
    }
    return url.href;
  } catch {
    return '';
  }
}

export function validRange(from: string, to: string) {
  const start = dayjs(from);
  const end = dayjs(to);
  if (start.format(dateFormat) !== from || end.format(dateFormat) !== to)
    return false;
  const days = end.diff(start, 'day');
  return days >= 0 && days < 366;
}
