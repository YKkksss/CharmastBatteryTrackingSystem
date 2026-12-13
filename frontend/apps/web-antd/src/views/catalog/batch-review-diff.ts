import type { ReviewSnapshot } from '#/api/core/batch-reviews';

import { $t } from '#/locales';

interface ReviewField {
  group: string;
  label: string;
  value: string;
}

export function snapshotSummary(
  snapshot: Pick<ReviewSnapshot, 'layout_titles' | 'page_content'>,
) {
  const titles = snapshot.layout_titles;
  return {
    ...snapshot.page_content?.summary,
    ...(titles?.h1 && { heading: titles.h1 }),
    ...(titles?.title && { page_title: titles.title }),
  };
}

export function snapshotFields(snapshot: null | ReviewSnapshot) {
  const fields = new Map<string, ReviewField>();
  if (!snapshot) return fields;
  function add(
    key: string,
    group: string,
    label: string,
    value: null | string,
  ) {
    fields.set(key, { group, label, value: value ?? '' });
  }

  const identity = $t('catalog.batchIdentity');
  add('brand', identity, $t('catalog.brand'), snapshot.identity.brand_name);
  add('model', identity, $t('catalog.brandModel'), snapshot.identity.model);
  add('color', identity, $t('catalog.color'), snapshot.identity.color);
  add('code', identity, $t('catalog.batchCode'), snapshot.identity.batch_code);
  add(
    'month',
    identity,
    $t('catalog.batchMonth'),
    snapshot.identity.manufacture_month,
  );
  add('language', identity, $t('publication.sourceLanguage'), snapshot.locale);
  add(
    'languages',
    identity,
    $t('publication.approvedLanguages'),
    snapshot.required_languages.join(', '),
  );
  add('url', identity, $t('catalog.route'), snapshot.public_url);
  add(
    'template',
    identity,
    $t('reviews.templateVersion'),
    snapshot.template_revision_id,
  );
  add(
    'brand-version',
    identity,
    $t('reviews.brandVersion'),
    snapshot.brand_revision_id,
  );
  add(
    'brand-website',
    identity,
    $t('reviews.brandWebsite'),
    snapshot.brand_theme?.official_website_url ?? null,
  );
  add(
    'brand-color',
    identity,
    $t('reviews.brandColor'),
    snapshot.brand_theme?.primary_color ?? null,
  );
  add(
    'brand-logo',
    identity,
    $t('reviews.brandLogo'),
    snapshot.brand_theme?.logo_file_id ?? null,
  );

  const summary = $t('reviews.summary');
  for (const [key, value] of Object.entries(snapshotSummary(snapshot))) {
    add(`summary/${key}`, summary, $t(`content-editor.summary.${key}`), value);
  }
  for (const field of snapshot.basic_info) {
    add(
      `basic/${field.key}`,
      $t('catalog.basics'),
      $t(`catalog.${field.key}`),
      field.value,
    );
  }
  const sections = snapshot.page_content?.sections ?? [];
  for (const section of sections) {
    add(
      `section-order/${section.key}`,
      section.title,
      $t('reviews.order'),
      section.number,
    );
    for (const [index, row] of section.rows.entries()) {
      add(
        `section/${section.key}/${row.key ?? index}`,
        section.title,
        row.label,
        [row.value, row.href].filter(Boolean).join('\n'),
      );
    }
  }

  for (const item of snapshot.attachments) {
    add(
      `attachment/${item.slot_key}`,
      $t('attachments.title'),
      item.display_name,
      [
        item.external_url || item.version_label || `V${item.version_no}`,
        item.original_filename,
        item.description,
        item.sha256 ? `SHA-256 ${item.sha256}` : undefined,
        item.file_version_id,
      ]
        .filter(Boolean)
        .join('\n'),
    );
  }

  const content = snapshot.source_data?.product_content;
  if (content) {
    for (const [key, section] of [
      ...Object.entries(content.sections ?? {}),
      ...(content.custom_sections ?? []).map(
        (item) => [item.id, item] as const,
      ),
    ]) {
      const projected = sections.find((item) => item.key === key);
      const group =
        section.title ||
        projected?.title ||
        (key === 'summary' ? summary : key);
      const visibility = (visible?: boolean) =>
        $t(visible === false ? 'reviews.hidden' : 'reviews.visible');
      add(
        `visibility/${key}`,
        group ?? summary,
        $t('reviews.visible'),
        visibility(section.visible),
      );
      const sectionFields = Array.isArray(section.fields)
        ? section.fields.map((item) => [item.id, item] as const)
        : Object.entries(section.fields ?? {});
      for (const [id, field] of [
        ...sectionFields,
        ...(section.custom ?? []).map((item) => [item.id, item] as const),
      ]) {
        const label =
          field.label ||
          projected?.rows.find((row) => row.key === id)?.label ||
          id;
        if (label)
          add(
            `visibility/${key}/${id}`,
            group ?? summary,
            label,
            visibility(field.visible),
          );
      }
    }
    for (const key of content.basic_hidden ?? []) {
      add(
        `basic-visibility/${key}`,
        $t('catalog.basics'),
        $t(`catalog.${key}`),
        $t('reviews.hidden'),
      );
    }
  }
  return fields;
}

export function snapshotDiff(
  before: null | ReviewSnapshot,
  after: ReviewSnapshot,
) {
  const current = snapshotFields(before);
  const submitted = snapshotFields(after);
  return [...new Set([...submitted.keys(), ...current.keys()])].flatMap(
    (key) => {
      const left = current.get(key);
      const right = submitted.get(key);
      if (
        left?.value === right?.value &&
        left?.label === right?.label &&
        left?.group === right?.group
      )
        return [];
      return [
        {
          after: right?.value,
          before: left?.value,
          group: right?.group ?? left?.group,
          key,
          label: right?.label ?? left?.label,
          oldLabel:
            left?.label !== right?.label && right ? left?.label : undefined,
        },
      ];
    },
  );
}
