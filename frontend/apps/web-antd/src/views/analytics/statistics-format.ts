import type { VisitSettings } from '#/api/core/analytics';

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

export function defaultRange(): [string, string] {
  const today = todayInShanghai.format();
  return [shiftDate(today, -29), today];
}

export function validRange(from: string, to: string) {
  const start = dayjs(from);
  const end = dayjs(to);
  if (start.format(dateFormat) !== from || end.format(dateFormat) !== to)
    return false;
  const days = end.diff(start, 'day');
  return days >= 0 && days < 366;
}
