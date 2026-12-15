import type { ScanPageLayout } from '#/api/core/brand-page-template';
import type { ContentInput, ProductContent } from '#/api/core/product-content';

type QrForm = Pick<ContentInput, 'attachments' | 'content'>;
type ScopedItems = Record<string, string[]>;

export const QR_HIDDEN_IDENTITY = ['color', 'batch_code', 'manufacture_month'];

export function canFoldQrFields(
  key: string,
  { attachments, content }: QrForm,
  boundImages: ReadonlySet<string>,
) {
  const section = content.sections[key];
  if (
    !section ||
    ![
      'composition',
      'extinguishing',
      'substances',
      'waste',
      'declaration',
    ].includes(key)
  )
    return false;
  const fields = Object.values(section.fields);
  return (
    fields.length > 0 &&
    fields.every((field) => !field.visible && !field.value.trim()) &&
    Object.values(section.groups).every((rows) => rows.length === 0) &&
    (key !== 'waste' ||
      !attachments.some(
        (file) => file.role === 'symbol' && !boundImages.has(file.slot_key),
      ))
  );
}

const capacityFields = [
  'approximate_weight',
  'rated_capacity',
  'nominal_energy',
  'rated_voltage',
];
const groupedBasicOrder = [
  'product_name',
  'battery_category',
  'chemistry',
  'model',
  'factory_model',
  'brand_name',
  ...capacityFields,
  'manufacture_location',
  'country_of_origin',
];

function sameOrder(left: string[] = [], right: string[] = []) {
  return (
    left.length === right.length &&
    left.every((key, index) => key === right[index])
  );
}

function union(left: string[] = [], right: string[] = []) {
  return [...new Set([...left, ...right])];
}

function addHidden(target: ScopedItems, scope: string, keys: string[]) {
  if (keys.length) target[scope] = union(target[scope], keys);
}

function fieldHidden(content: ProductContent, layout: ScanPageLayout) {
  const hidden = { ...layout.hidden_fields };
  addHidden(hidden, 'basic', content.basic_hidden);
  addHidden(
    hidden,
    'specifications',
    content.basic_hidden.filter((key) => capacityFields.includes(key)),
  );
  for (const [key, section] of Object.entries(content.sections)) {
    addHidden(hidden, key, [
      ...Object.entries(section.fields)
        .filter(([, field]) => field.visible === false)
        .map(([id]) => id),
      ...section.custom
        .filter((field) => field.visible === false)
        .map((field) => field.id),
    ]);
  }
  for (const section of content.custom_sections) {
    addHidden(
      hidden,
      section.id,
      section.fields
        .filter((field) => field.visible === false)
        .map((field) => field.id),
    );
  }
  return hidden;
}

function customFields(content: ProductContent, section: string) {
  return (
    content.sections[section]?.custom ??
    content.custom_sections.find((item) => item.id === section)?.fields ??
    []
  );
}

function customRows(content: ProductContent, section: string, field: string) {
  const value = customFields(content, section).find(
    (item) => item.id === field,
  )?.value;
  if (typeof value !== 'object') return [];
  if ('rows' in value) return value.rows;
  return 'items' in value ? value.items : [];
}

export function effectiveQrLayout(
  { attachments, content }: QrForm,
  layout: ScanPageLayout,
  isBatch = false,
): ScanPageLayout {
  const hiddenFields = fieldHidden(content, layout);
  const hiddenRows = { ...layout.hidden_rows };
  const hiddenSections = [
    ...Object.entries(content.sections)
      .filter(([, section]) => section.visible === false)
      .map(([key]) => key),
    ...content.custom_sections
      .filter((section) => section.visible === false)
      .map((section) => section.id),
  ];
  for (const [sectionKey, section] of Object.entries(content.sections)) {
    for (const [groupKey, rows] of Object.entries(section.groups)) {
      addHidden(
        hiddenRows,
        `${sectionKey}.${groupKey}`,
        rows.filter((row) => row.visible === false).map((row) => row.id),
      );
    }
  }
  for (const section of [
    ...Object.keys(content.sections),
    ...content.custom_sections.map((item) => item.id),
  ]) {
    for (const field of customFields(content, section)) {
      addHidden(
        hiddenRows,
        `${section}.${field.id}`,
        customRows(content, section, field.id)
          .filter((row) => row.visible === false)
          .map((row) => row.id),
      );
    }
  }

  const hiddenBasic = new Set([
    ...(isBatch ? [] : QR_HIDDEN_IDENTITY),
    ...(hiddenFields.basic ?? []),
  ]);
  const knownBasic = new Set([
    ...groupedBasicOrder,
    ...(content.sections.basic?.custom ?? []).map((field) => field.id),
  ]);
  const basicOrder = layout.field_order?.basic ?? [];
  const usesBasicOrder = basicOrder.some(
    (key) => knownBasic.has(key) && !hiddenBasic.has(key),
  );
  return {
    ...layout,
    field_order:
      usesBasicOrder || isBatch
        ? layout.field_order
        : {
            ...layout.field_order,
            basic: union(basicOrder, groupedBasicOrder),
          },
    hidden_attachments: union(
      layout.hidden_attachments,
      attachments
        .filter((file) => file.visible === false)
        .map((file) => file.slot_key),
    ),
    hidden_fields: hiddenFields,
    hidden_rows: hiddenRows,
    hidden_sections: isBatch
      ? union(layout.hidden_sections, hiddenSections)
      : hiddenSections,
    section_order: isBatch
      ? union(
          layout.section_order?.filter((key) => content.order.includes(key)),
          content.order,
        )
      : content.order,
  };
}

function updateVisibility(
  previous: string[] = [],
  next: string[] = [],
  saved: string[] | undefined,
  show: (key: string) => void,
): string[] | undefined {
  if (sameOrder(previous, next)) return saved;
  const desired = new Set(next);
  const wasHidden = new Set(previous);
  const overlay = new Set(saved);
  for (const key of wasHidden) {
    if (!desired.has(key)) {
      overlay.delete(key);
      show(key);
    }
  }
  for (const key of desired) {
    if (!wasHidden.has(key)) overlay.add(key);
  }
  return overlay.size ? [...overlay] : undefined;
}

function updateScopedVisibility(
  previous: ScopedItems = {},
  next: ScopedItems = {},
  saved: ScopedItems = {},
  show: (scope: string, key: string) => void,
) {
  const result = { ...saved };
  for (const scope of union(Object.keys(previous), Object.keys(next))) {
    if (sameOrder(previous[scope], next[scope])) continue;
    const hidden = updateVisibility(
      previous[scope],
      next[scope],
      result[scope],
      (key) => show(scope, key),
    );
    if (hidden) result[scope] = hidden;
    else delete result[scope];
  }
  return result;
}

function storeScopedOrder(
  previous: ScopedItems = {},
  next: ScopedItems = {},
  saved?: ScopedItems,
) {
  const changed = Object.entries(next).filter(
    ([scope, keys]) => !sameOrder(previous[scope], keys),
  );
  return changed.length ? { ...saved, ...Object.fromEntries(changed) } : saved;
}

export function updateQrLayout(
  form: QrForm,
  saved: ScanPageLayout,
  next: ScanPageLayout,
  isBatch = false,
): ScanPageLayout {
  const previous = effectiveQrLayout(form, saved, isBatch);
  const {
    attachment_order: attachmentOrder,
    field_order: fieldOrder,
    hidden_attachments: hiddenAttachments,
    hidden_fields: hiddenFields,
    hidden_rows: hiddenRows,
    hidden_sections: hiddenSections,
    row_order: rowOrder,
    section_order: sectionOrder,
    ...style
  } = next;
  const { content } = form;

  if (sectionOrder && !sameOrder(previous.section_order, sectionOrder)) {
    content.order = sectionOrder.filter((key) => key !== 'summary');
  }
  if (!sameOrder(previous.hidden_sections, hiddenSections)) {
    const hiddenSectionKeys = new Set(hiddenSections);
    for (const [id, section] of [
      ...Object.entries(content.sections),
      ...content.custom_sections.map((item) => [item.id, item] as const),
    ]) {
      const visible = !hiddenSectionKeys.has(id);
      if ((section.visible !== false) !== visible) section.visible = visible;
    }
  }

  const retainedLegacyCapacity: ScopedItems = {};
  const fieldOverlay = updateScopedVisibility(
    previous.hidden_fields,
    hiddenFields,
    saved.hidden_fields,
    (scope, key) => {
      const legacyBasic = content.basic_hidden.includes(key);
      if (
        legacyBasic &&
        (scope === 'basic' ||
          (scope === 'specifications' && capacityFields.includes(key)))
      ) {
        content.basic_hidden = content.basic_hidden.filter(
          (item) => item !== key,
        );
        const otherScope = scope === 'basic' ? 'specifications' : 'basic';
        if (
          capacityFields.includes(key) &&
          hiddenFields?.[otherScope]?.includes(key)
        ) {
          addHidden(retainedLegacyCapacity, otherScope, [key]);
        }
      }
      const section = content.sections[scope];
      const field =
        section?.fields[key] ??
        section?.custom.find((item) => item.id === key) ??
        content.custom_sections
          .find((item) => item.id === scope)
          ?.fields.find((item) => item.id === key);
      if (field) field.visible = true;
    },
  );
  for (const [scope, keys] of Object.entries(retainedLegacyCapacity)) {
    addHidden(fieldOverlay, scope, keys);
  }
  const rowOverlay = updateScopedVisibility(
    previous.hidden_rows,
    hiddenRows,
    saved.hidden_rows,
    (scope, key) => {
      const [sectionKey, groupKey] = scope.split('.');
      if (!sectionKey || !groupKey) return;
      const row =
        content.sections[sectionKey]?.groups[groupKey]?.find(
          (item) => item.id === key,
        ) ??
        customRows(content, sectionKey, groupKey).find(
          (item) => item.id === key,
        );
      if (row) row.visible = true;
    },
  );
  const attachmentOverlay = updateVisibility(
    previous.hidden_attachments,
    hiddenAttachments,
    saved.hidden_attachments,
    (key) => {
      const file = form.attachments.find((item) => item.slot_key === key);
      if (file) file.visible = true;
    },
  );

  return {
    ...saved,
    ...style,
    attachment_order: sameOrder(previous.attachment_order, attachmentOrder)
      ? saved.attachment_order
      : attachmentOrder,
    field_order: storeScopedOrder(
      previous.field_order,
      fieldOrder,
      saved.field_order,
    ),
    hidden_attachments: attachmentOverlay,
    hidden_fields: Object.keys(fieldOverlay).length ? fieldOverlay : undefined,
    hidden_rows: Object.keys(rowOverlay).length ? rowOverlay : undefined,
    hidden_sections: undefined,
    row_order: storeScopedOrder(previous.row_order, rowOrder, saved.row_order),
    section_order: undefined,
  };
}

const scopedLayoutKeys = [
  'field_order',
  'hidden_fields',
  'hidden_rows',
  'required_fields',
  'row_order',
] as const;

export function mergeBatchLayout(
  inherited: ScanPageLayout,
  overrides: ScanPageLayout,
): ScanPageLayout {
  const merged = { ...inherited, ...overrides };
  for (const key of [...scopedLayoutKeys, 'colors'] as const) {
    if (inherited[key] || overrides[key]) {
      Object.assign(merged, {
        [key]: { ...inherited[key], ...overrides[key] },
      });
    }
  }
  return merged;
}

export function updateBatchLayout(
  form: QrForm,
  inherited: ScanPageLayout,
  saved: ScanPageLayout,
  next: ScanPageLayout,
): ScanPageLayout {
  const merged = mergeBatchLayout(inherited, saved);
  const previous = effectiveQrLayout(form, merged, true);
  updateQrLayout(form, merged, next, true);
  const result = { ...saved };
  for (const key of scopedLayoutKeys) {
    const updated = storeScopedOrder(previous[key], next[key], saved[key]);
    if (updated) result[key] = updated;
  }
  for (const key of [
    'attachment_order',
    'hidden_attachments',
    'hidden_sections',
    'section_order',
  ] as const) {
    if (!sameOrder(previous[key], next[key])) result[key] = next[key] ?? [];
  }
  for (const key of ['home_url', 'home_visible', 'variant'] as const) {
    if (previous[key] !== next[key])
      Object.assign(result, { [key]: next[key] });
  }
  const colors = { ...saved.colors };
  for (const key of new Set([
    ...Object.keys(previous.colors ?? {}),
    ...Object.keys(next.colors ?? {}),
  ]) as Set<keyof NonNullable<ScanPageLayout['colors']>>) {
    if (previous.colors?.[key] !== next.colors?.[key]) {
      const value = next.colors?.[key];
      if (value === undefined) delete colors[key];
      else colors[key] = value;
    }
  }
  if (Object.keys(colors).length || saved.colors) result.colors = colors;
  return result;
}
