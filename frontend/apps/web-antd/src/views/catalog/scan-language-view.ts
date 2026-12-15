import type { BatchAttachment } from '#/api/core/files';
import type {
  ContentInput,
  ContentLayout,
  CustomValue,
  Labelled,
} from '#/api/core/product-content';
import type { ScanTranslations } from '#/api/core/scan-translations';

type Units = Record<string, string>;
type Draft = Omit<ContentInput, 'attachments'> & { attachments: BatchAttachment[] };

export function availableLanguages(state?: ScanTranslations) {
  if (!state) return [];
  return [
    state.source_locale,
    ...state.languages
      .filter(({ locale, status }) =>
        (status === 'ready' || status === 'stale') && locale !== state.source_locale &&
        Object.keys(state.units[locale] ?? {}).length > 0,
      )
      .map(({ locale }) => locale),
  ];
}

function copy<T>(value: T): T {
  return JSON.parse(JSON.stringify(value));
}

export function translatedSectionView(form: Draft, layout: ContentLayout, units: Units) {
  const draft = copy(form);
  const schema = copy(layout);
  const { content } = draft;

  function label(item: Labelled, path: string) {
    const value = units[path];
    if (value) item.en = item.zh = value;
  }

  function rows(items: { id: string; values: Units }[], path: string) {
    for (const [index, row] of items.entries()) {
      for (const key of Object.keys(row.values)) {
        const value = units[`${path}.rows.${row.id || index}.${key}`];
        if (value) row.values[key] = value;
      }
    }
  }

  function custom(fields: CustomValue[], prefix: string) {
    for (const field of fields) {
      const path = `${prefix}.fields.${field.id}`;
      field.label = units[`${path}.label`] ?? field.label;
      const value = field.value;
      if (typeof value === 'string') {
        field.value = units[`${path}.value`] ?? value;
      } else if ('items' in value) {
        for (const item of value.items)
          item.value = units[`${path}.items.${item.id}`] ?? item.value;
      } else if ('columns' in value) {
        for (const col of value.columns)
          col.label = units[`${path}.columns.${col.id}`] ?? col.label;
        rows(value.rows, path);
      }
    }
  }

  for (const key of Object.keys(draft.basic_info) as (keyof Draft['basic_info'])[]) {
    const value = units[`basic.${key}`];
    if (value) draft.basic_info[key] = value;
  }
  for (const section of schema.sections) {
    const key = section.key;
    const data = content.sections[key];
    if (!data) continue;
    const prefix = `sections.${key}`;
    label(section, `${prefix}.title`);
    data.title = units[`${prefix}.title`] ?? data.title;
    for (const field of section.fields) {
      const path = `${prefix}.fields.${field.key}`;
      label(field, `${path}.label`);
      const item = data.fields[field.key];
      const value = key === 'summary' ? units[`summary.${field.key}`] : units[`${path}.value`];
      if (item && value) item.value = value;
    }
    for (const group of section.groups) {
      const path = `${prefix}.groups.${group.key}`;
      label(group, `${path}.title`);
      for (const col of group.fields) label(col, `${path}.columns.${col.key}`);
      rows(data.groups[group.key] ?? [], path);
    }
    custom(data.custom, prefix);
  }
  for (const section of content.custom_sections) {
    const path = `sections.${section.id}`;
    section.title = units[`${path}.title`] ?? section.title;
    custom(section.fields, path);
  }
  for (const file of draft.attachments) {
    const path = `attachments.${file.slot_key}`;
    file.display_name = units[`${path}.display_name`] ?? file.display_name;
    file.description = units[`${path}.description`] ?? file.description;
  }
  return { draft, schema };
}
