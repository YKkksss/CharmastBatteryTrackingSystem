import type { ModelQrLanguageChange } from '#/api/core/model-qr';

import { $t } from '#/locales';

export const contentLanguageOptions = [
  ['zh-CN', '中文', '简体中文'],
  ['en', 'English', '英语'],
  ['de', 'Deutsch', '德语'],
  ['fr', 'Français', '法语'],
  ['es', 'Español', '西班牙语'],
  ['it', 'Italiano', '意大利语'],
  ['nl', 'Nederlands', '荷兰语'],
  ['bg', 'Български', '保加利亚语'],
  ['hr', 'Hrvatski', '克罗地亚语'],
  ['cs', 'Čeština', '捷克语'],
  ['da', 'Dansk', '丹麦语'],
  ['et', 'Eesti', '爱沙尼亚语'],
  ['fi', 'Suomi', '芬兰语'],
  ['el', 'Ελληνικά', '希腊语'],
  ['hu', 'Magyar', '匈牙利语'],
  ['ga', 'Gaeilge', '爱尔兰语'],
  ['lv', 'Latviešu', '拉脱维亚语'],
  ['lt', 'Lietuvių', '立陶宛语'],
  ['mt', 'Malti', '马耳他语'],
  ['pl', 'Polski', '波兰语'],
  ['pt', 'Português', '葡萄牙语'],
  ['ro', 'Română', '罗马尼亚语'],
  ['sk', 'Slovenčina', '斯洛伐克语'],
  ['sl', 'Slovenščina', '斯洛文尼亚语'],
  ['sv', 'Svenska', '瑞典语'],
].map(([value, nativeName, chineseName]) => ({
  disabled: value !== 'en' && value !== 'zh-CN',
  label: `${nativeName} · ${chineseName}`,
  value,
}));

export function contentLanguageLabel(locale: string) {
  return contentLanguageOptions.find(({ value }) => value === locale)?.label ?? locale;
}

export function scanPreviewLanguageOptions(locales: string[]) {
  return locales.map((value) => ({ label: contentLanguageLabel(value), value }));
}
export function modelQrComparisonLanguageOptions(changes: ModelQrLanguageChange[]) {
  return changes.map(({ locale, status }) => ({
    label: `${contentLanguageLabel(locale)} · ${$t(`model-qr.languageChange.${status}`)}`,
    value: locale,
  }));
}
