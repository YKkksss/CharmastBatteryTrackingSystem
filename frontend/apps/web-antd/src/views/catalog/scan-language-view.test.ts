import type { ScanTranslations } from '#/api/core/scan-translations';

import { expect, it } from 'vitest';

import { availableLanguages, translatedSectionView } from './scan-language-view';

it('允许查看完整译文和原文更新后仍有匹配字段的译文', () => {
  const state: ScanTranslations = {
    source_locale: 'en',
    source_units: { title: 'Title' },
    languages: [
      { locale: 'en', status: 'source' },
      { locale: 'de', status: 'ready' },
      { locale: 'cs', status: 'failed' },
      { locale: 'fr', status: 'stale' },
      { locale: 'it', status: 'partial' },
      { locale: 'es', status: 'ready' },
    ].map((row) => ({ ...row, done: 0, error: null, total: 1 })) as ScanTranslations['languages'],
    units: { de: { title: 'Titel' }, fr: { title: 'Titre' } },
  };
  expect(availableLanguages(state)).toEqual(['en', 'de', 'fr']);
  state.units.fr = {};
  expect(availableLanguages(state)).toEqual(['en', 'de']);
  state.languages = [];
  expect(availableLanguages(state)).toEqual(['en']);
  expect(availableLanguages()).toEqual([]);
});

it('译文按稳定标识覆盖栏目、字段、列表、表格和附件，保留原稿及缺译数据', () => {
  type Args = Parameters<typeof translatedSectionView>;
  const form = {
    locale: 'en',
    basic_info: { name: 'Battery', model: 'B0001' },
    attachments: [{ slot_key: 'pdf', display_name: 'Report' }],
    content: {
      sections: {
        safety: {
          title: 'Safety',
          fields: { note: { value: 'Attention' } },
          groups: { marks: [{ id: 'm', values: { name: 'Mark' } }] },
          custom: [{ id: 'tips', label: 'Tips', value: { items: [{ id: 'a', value: 'Read' }] } }],
        },
      },
      custom_sections: [{
        id: 'extra', title: 'Extra', fields: [{
          id: 'table', value: {
            columns: [{ id: 'c', label: 'Name' }],
            rows: [{ id: 'r', values: { c: 'Test' } }],
          },
        }],
      }],
    },
  } as unknown as Args[0];
  const layout = {
    sections: [{ key: 'safety', fields: [{ key: 'note' }], groups: [{ key: 'marks', fields: [] }] }],
  } as unknown as Args[1];
  const before = JSON.stringify([form, layout]);
  const { draft, schema } = translatedSectionView(form, layout, {
    'basic.name': '电池',
    'attachments.pdf.display_name': '报告',
    'sections.safety.title': '安全',
    'sections.safety.fields.note.label': '提示',
    'sections.safety.fields.note.value': '注意',
    'sections.safety.groups.marks.rows.m.name': '标志',
    'sections.safety.fields.tips.items.a': '阅读',
    'sections.extra.fields.table.columns.c': '姓名',
    'sections.extra.fields.table.rows.r.c': '测试',
  });
  expect(draft.basic_info).toMatchObject({ name: '电池', model: 'B0001' });
  expect(draft.attachments[0]?.display_name).toBe('报告');
  expect(schema.sections[0]?.fields[0]).toMatchObject({ en: '提示', zh: '提示' });
  expect(draft.content.sections.safety).toMatchObject({
    title: '安全',
    fields: { note: { value: '注意' } },
    groups: { marks: [{ values: { name: '标志' } }] },
    custom: [{ value: { items: [{ value: '阅读' }] } }],
  });
  expect(draft.content.custom_sections[0]?.fields[0]?.value).toMatchObject({
    columns: [{ label: '姓名' }], rows: [{ values: { c: '测试' } }],
  });
  expect(JSON.stringify([form, layout])).toBe(before);
});
