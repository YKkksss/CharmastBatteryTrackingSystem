import type { BatchBasicInfo } from './catalog';
import type { BatchAttachment } from './files';
import type {
  ContentSection,
  ProductContent,
  ProductTemplate,
} from './product-content';

import { requestClient } from '#/api/request';

interface ModelImportSource {
  filename: string;
  row: number;
  sheet: string;
}

export interface ModelImportInput extends ModelImportSource {
  basic_info: BatchBasicInfo;
  batch_number: string;
  brand_hint?: string;
  brand_model: string;
  color_matches?: { name: string; variant_id: null | string }[];
  color_names: string[];
  content: Omit<Partial<ProductContent>, 'sections'> & {
    sections?: Record<string, Partial<ContentSection>>;
  };
  existing_model_id?: null | string;
  factory_model: string;
  locale: 'en' | 'zh-CN';
  manufacture_month: string;
  template_revision_id?: string;
}

export interface ModelImportIssue extends ModelImportSource {
  errors: string[];
}

export interface ModelImportPreviewRow extends ModelImportInput {
  attachments?: BatchAttachment[];
  errors: string[];
  review_fields?: { cell: string; label: string; value: string }[];
  warnings: string[];
}

export type ModelImportTemplate = Pick<
  ProductTemplate,
  'id' | 'name' | 'version'
>;

export interface ModelImportPreview {
  brand_id?: null | string;
  files: { error?: null | string; filename: string }[];
  items: ModelImportPreviewRow[];
  template?: ModelImportTemplate;
}

interface ModelImportResult {
  items: (ModelImportSource & {
    batch_ids: string[];
    brand_model: string;
    factory_model: string;
    model_id: string;
    reused_model: boolean;
  })[];
  total: number;
}

const importPath = (brandId: string) =>
  `/brands/${encodeURIComponent(brandId)}/models/import`;

export const modelImportApi = {
  preview(
    brandId: string | undefined,
    files: File[],
    signal: AbortSignal,
    templateId?: string,
  ) {
    const form = new FormData();
    for (const file of files) form.append('files', file);
    if (templateId) form.append('template_id', templateId);
    return requestClient.post<ModelImportPreview>(
      brandId ? `${importPath(brandId)}-preview` : '/models/import-preview',
      form,
      {
        headers: { 'Content-Type': 'multipart/form-data' },
        signal,
        timeout: 120_000,
      },
    );
  },
  validate(brandId: string, items: ModelImportInput[], signal: AbortSignal) {
    return requestClient.post<{ items: ModelImportIssue[] }>(
      `${importPath(brandId)}-validate`,
      { items },
      { signal, timeout: 60_000 },
    );
  },
  save(brandId: string, items: ModelImportInput[], key: string) {
    return requestClient.post<ModelImportResult>(
      importPath(brandId),
      { items },
      { headers: { 'Idempotency-Key': key }, timeout: 120_000 },
    );
  },
};

export function modelImportRowKey(row: ModelImportSource) {
  return JSON.stringify([row.filename, row.sheet, row.row]);
}

export function modelImportConflicts(error: unknown) {
  const failure = error as null | {
    response?: { data?: { details?: { items?: ModelImportIssue[] } } };
  };
  const items = failure?.response?.data?.details?.items;
  return Array.isArray(items) ? items : undefined;
}
