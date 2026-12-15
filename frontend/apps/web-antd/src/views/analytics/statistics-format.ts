import dayjs from 'dayjs';

const timeZone = 'Asia/Shanghai';
const dateFormat = 'YYYY-MM-DD';
const todayInShanghai = new Intl.DateTimeFormat('sv-SE', { timeZone });
const dateTime = new Intl.DateTimeFormat('sv-SE', {
  dateStyle: 'short',
  timeStyle: 'medium',
  timeZone,
});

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
