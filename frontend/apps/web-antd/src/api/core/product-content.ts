import type { ScanPageLayout } from './brand-page-template';
import type {
  BatchBasicInfo,
  CatalogBatch,
  CatalogModel,
} from './catalog';
import type { BatchAttachment, BatchAttachmentInput } from './files';

import { requestClient } from '#/api/request';

export type FieldKind =
  | 'date'
  | 'https'
  | 'manufacture_date'
  | 'month'
  | 'text'
  | 'textarea';
export type CustomFieldKind =
  | 'image'
  | 'list'
  | 'measurement'
  | 'table'
  | FieldKind;
export const measuredFields = [
  'approximate_weight',
  'rated_capacity',
  'nominal_energy',
  'rated_voltage',
] as const;
export type MeasuredField = (typeof measuredFields)[number];
export interface MeasurementValue {
  number: string;
  unit: string;
}
export interface ImageValue {
  slot_key: string;
}
export interface ListValue {
  items: { id: string; value: string; visible: boolean }[];
}
export interface TableValue {
  columns: { id: string; label: string }[];
  rows: ContentRow[];
}
export interface Labelled {
  en: string;
  key: string;
  zh: string;
}
export interface FieldDefinition extends Labelled {
  kind: FieldKind;
}
export interface GroupDefinition extends Labelled {
  fields: FieldDefinition[];
}
export interface SectionDefinition extends Labelled {
  fields: FieldDefinition[];
  groups: GroupDefinition[];
  number: string;
}
export interface ContentLayout {
  factory_location_labels?: Record<string, string>;
  identity: FieldDefinition[];
  sections: SectionDefinition[];
}
export interface ContentValue {
  value: string;
  visible: boolean;
}
export interface ContentRow {
  id: string;
  image_slot_key?: string;
  values: Record<string, string>;
  visible: boolean;
}
export interface CustomValue {
  id: string;
  kind: CustomFieldKind;
  label: string;
  value: ImageValue | ListValue | MeasurementValue | string | TableValue;
  visible: boolean;
}
export interface ContentSection {
  custom: CustomValue[];
  fields: Record<string, ContentValue>;
  groups: Record<string, ContentRow[]>;
  title: string;
  visible: boolean;
}
export interface CustomSection {
  fields: CustomValue[];
  id: string;
  title: string;
  visible: boolean;
}
export interface ProductContent {
  basic_hidden: string[];
  basic_measurements?: Partial<Record<MeasuredField, MeasurementValue>>;
  custom_sections: CustomSection[];
  order: string[];
  removed_sections?: string[];
  sections: Record<string, ContentSection>;
}

export function hasCustomFieldValue(field: CustomValue) {
  const { value } = field;
  if (typeof value === 'string') return !!value.trim();
  if ('slot_key' in value) return !!value.slot_key;
  if ('number' in value) return !!(value.number.trim() || value.unit.trim());
  if ('items' in value) return value.items.length > 0;
  return value.columns.length > 0 || value.rows.length > 0;
}

export function contentImageSections(content?: Partial<ProductContent>) {
  const slots = new Map<string, string>();
  function register(section: string, fields: CustomValue[]) {
    for (const { value } of fields) {
      if (typeof value !== 'string' && 'slot_key' in value) {
        slots.set(value.slot_key, section);
      }
    }
  }
  for (const [key, section] of Object.entries(content?.sections ?? {})) {
    register(key, section.custom ?? []);
    for (const rows of Object.values(section.groups)) {
      for (const { image_slot_key: slot } of rows) {
        if (slot) slots.set(slot, key);
      }
    }
  }
  for (const section of content?.custom_sections ?? []) {
    register(section.id, section.fields);
  }
  return slots;
}

export function contentImageSlots(content: ProductContent) {
  return new Set(contentImageSections(content).keys());
}
export interface ContentInput {
  attachments: BatchAttachmentInput[];
  basic_info: BatchBasicInfo;
  content: ProductContent;
  inherit_current_layout?: boolean;
  layout?: ScanPageLayout;
  locale: string;
}
export interface ContentDraft extends ContentInput {
  attachments: BatchAttachment[];
  inherited_layout?: ScanPageLayout;
  revision_id: string;
  version: number;
}
export interface BatchContentDraft extends ContentDraft {
  batch: CatalogBatch;
  can_adopt_layout?: boolean;
}

export interface ModelContentDraft extends ContentDraft {
  has_saved_content: boolean;
  model: CatalogModel;
  source: 'model' | 'product_template';
}
export type ModelNames = Pick<CatalogModel, 'brand_model'>;
export interface ModelContentInput extends ContentInput {
  model_identity?: ModelNames & { version: number };
  save_content?: boolean;
}
const brandPath = (brand: string) => `/brands/${encodeURIComponent(brand)}`;
const batchPath = (brand: string, batch: string) =>
  `${brandPath(brand)}/batches/${encodeURIComponent(batch)}/draft/content`;
const modelPath = (brand: string, model: string) =>
  `${brandPath(brand)}/models/${encodeURIComponent(model)}/draft/content`;
const versionHeader = (version: number) => ({ 'If-Match': `"${version}"` });

export const contentApi = {
  layout(signal: AbortSignal) {
    return requestClient.get<ContentLayout>('/catalog/content-layout', {
      signal,
    });
  },
  model(brand: string, id: string, signal: AbortSignal) {
    return requestClient.get<ModelContentDraft>(modelPath(brand, id), {
      signal,
    });
  },
  saveModel(
    brand: string,
    id: string,
    version: number,
    input: ModelContentInput,
  ) {
    return requestClient.put<ModelContentDraft>(modelPath(brand, id), input, {
      headers: versionHeader(version),
    });
  },
  previewModel(
    brand: string,
    id: string,
    input: ContentInput & { model_identity?: ModelNames },
    signal: AbortSignal,
  ) {
    return requestClient.post<{ html: string }>(
      `${modelPath(brand, id)}-preview`,
      input,
      { signal },
    );
  },
  batch(brand: string, id: string, signal: AbortSignal) {
    return requestClient.get<BatchContentDraft>(batchPath(brand, id), {
      signal,
    });
  },
  saveBatch(brand: string, id: string, version: number, input: ContentInput) {
    return requestClient.put<BatchContentDraft>(batchPath(brand, id), input, {
      headers: versionHeader(version),
    });
  },
  preview(
    brand: string,
    batch: string,
    input: ContentInput,
    signal: AbortSignal,
  ) {
    const path = `${batchPath(brand, batch)}-preview`;
    return requestClient.post<{
      html: string;
      inherited_layout?: ScanPageLayout;
    }>(path, input, { signal });
  },
};
