import type { ScanPageLayout } from './brand-page-template';
import type {
  BatchBasicInfo,
  CatalogBatch,
  CatalogModel,
  CatalogPage,
} from './catalog';
import type { BatchAttachment, BatchAttachmentInput } from './files';

import { requestClient } from '#/api/request';

export type FieldKind = 'date' | 'https' | 'month' | 'text' | 'textarea';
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
  locale: 'en' | 'zh-CN';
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
export type ModelNames = Pick<CatalogModel, 'brand_model' | 'factory_model'>;
export interface ModelContentInput extends ContentInput {
  model_identity?: ModelNames & { version: number };
  save_content?: boolean;
}
export interface ProductTemplate {
  brand_id: string;
  description: string;
  id: string;
  name: string;
  updated_at: string;
  version: number;
}
export type TemplateInput = ContentInput &
  Pick<ProductTemplate, 'description' | 'name'>;
export type TemplateDraft = ContentDraft & ProductTemplate;

const brandPath = (brand: string) => `/brands/${encodeURIComponent(brand)}`;
const templatesPath = (brand: string) =>
  `${brandPath(brand)}/product-templates`;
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
  templates(
    brand: string | undefined,
    q: string,
    page: number,
    pageSize: number,
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<ProductTemplate>>(
      brand ? templatesPath(brand) : '/catalog/product-templates',
      {
        params: { page, page_size: pageSize, q: q || undefined },
        signal,
      },
    );
  },
  async templateOptions(
    brand: string,
    q: string,
    signal: AbortSignal,
  ): Promise<{ label: string; value: string }[]> {
    const { items } = await requestClient.get<
      CatalogPage<Pick<ProductTemplate, 'id' | 'name'>>
    >(`${brandPath(brand)}/product-template-options`, {
      params: { page: 1, page_size: 50, q: q || undefined },
      signal,
    });
    return items.map(({ id, name }) => ({ label: name, value: id }));
  },
  template(brand: string, id: string, signal: AbortSignal) {
    return requestClient.get<TemplateDraft>(
      `${templatesPath(brand)}/${encodeURIComponent(id)}`,
      { signal },
    );
  },
  saveTemplate(
    brand: string,
    input: TemplateInput,
    key: string,
    source?: ProductTemplate,
  ) {
    if (source)
      return requestClient.put<TemplateDraft>(
        `${templatesPath(brand)}/${encodeURIComponent(source.id)}`,
        input,
        {
          headers: versionHeader(source.version),
        },
      );
    return requestClient.post<TemplateDraft>(templatesPath(brand), input, {
      headers: { 'Idempotency-Key': key },
    });
  },
  bind(brand: string, model: CatalogModel, templateId: null | string) {
    return requestClient.put<CatalogModel>(
      `${brandPath(brand)}/models/${encodeURIComponent(model.id)}/product-template`,
      { template_id: templateId },
      { headers: versionHeader(model.version) },
    );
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
    batch: string | undefined,
    input: ContentInput,
    signal: AbortSignal,
  ) {
    const path = batch
      ? `${batchPath(brand, batch)}-preview`
      : `${brandPath(brand)}/product-template-preview`;
    return requestClient.post<{
      html: string;
      inherited_layout?: ScanPageLayout;
    }>(path, input, { signal });
  },
};
