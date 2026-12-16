export const complianceKeys = ['declaration', 'reports'];

export function documentTitle(title: string | undefined, locale: string) {
  return complianceTitle(
    title,
    locale === 'zh-CN' ? '相关合规文件' : 'Related compliance documents',
  );
}

export function hasChineseTitle(title: string, locale?: string) {
  return locale === 'en' && /\p{Script=Han}/u.test(title);
}

export function complianceTitle(title: string | undefined, fallback: string) {
  const value = title?.trim();
  return value && ![
    '符合性声明', '声明与文件', '相关测试报告', '相关合规文件',
    'Declaration of conformity', 'Declarations and documents',
    'Related test reports', 'Related compliance documents',
  ].includes(value) ? value : fallback;
}

export function groupedSectionKeys(keys: string[]) {
  const primary = keys.includes('declaration') ? 'declaration' : 'reports';
  return [...new Set(keys.map((key) => complianceKeys.includes(key) ? primary : key))];
}

export function expandSections(keys: string[], members: string[]) {
  return keys.flatMap((key) => members.includes(key) ? members : [key]);
}

export function groupedHidden(hidden: string[] = [], members: string[]) {
  if (members.length < 2) return hidden;
  const other = hidden.filter((key) => !members.includes(key));
  return members.every((key) => hidden.includes(key))
    ? [...other, members[0]!]
    : other;
}

export function expandHidden(next: string[], previous: string[] = [], members: string[]) {
  if (members.length < 2) return next;
  if (next.includes(members[0]!)) return expandSections(next, members);
  return members.every((key) => previous.includes(key))
    ? next
    : [...next, ...members.filter((key) => previous.includes(key))];
}
