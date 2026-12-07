import type {
  BatchBasicInfo,
  CatalogBatch,
  CatalogModel,
  CatalogPage,
} from './catalog';
import type { BatchAttachment, BatchAttachmentInput } from './files';

import { requestClient } from '#/api/request';

export type FieldKind = 'date' | 'https' | 'text' | 'textarea';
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
  values: Record<string, string>;
  visible: boolean;
}
export interface CustomValue extends ContentValue {
  id: string;
  kind: FieldKind;
  label: string;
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
  custom_sections: CustomSection[];
  order: string[];
  removed_sections?: string[];
  sections: Record<string, ContentSection>;
}
export interface ContentInput {
  attachments: BatchAttachmentInput[];
  basic_info: BatchBasicInfo;
  content: ProductContent;
  locale: 'en' | 'zh-CN';
}
export interface ContentDraft extends ContentInput {
  attachments: BatchAttachment[];
  revision_id: string;
  version: number;
}
export interface BatchContentDraft extends ContentDraft {
  batch: CatalogBatch;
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
    return requestClient.post<{ html: string }>(path, input, { signal });
  },
};
