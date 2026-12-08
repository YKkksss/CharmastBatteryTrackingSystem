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

interface ModelImportIdentity extends ModelImportSource {
  brand_hint?: null | string;
  brand_model: string;
  existing_model_id?: null | string;
}

export interface ModelImportInput extends ModelImportIdentity {
  basic_info: BatchBasicInfo;
  batch_number: string;
  color_matches?: { name: string; variant_id: null | string }[];
  color_names: string[];
  content: Omit<Partial<ProductContent>, 'sections'> & {
    sections?: Record<string, Partial<ContentSection>>;
  };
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
  brand_id?: null | string;
  brand_name?: null | string;
  brand_source?: 'fallback' | 'workbook' | null;
  errors: string[];
  planned_batch_count?: number;
  planned_qr_count?: number;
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

export interface ModelImportSelection {
  fallback_brand_id?: string;
  generate_qr: boolean;
  items: (ModelImportIdentity &
    Partial<ModelImportInput> & { brand_id: string })[];
}

export interface ModelImportResult {
  created_qrs: number;
  items: (ModelImportSource & {
    batch_ids: string[];
    brand_id: string;
    brand_model: string;
    factory_model: string;
    model_id: string;
    qr_id?: null | string;
    qr_token?: null | string;
    qr_url?: null | string;
    reused_model: boolean;
  })[];
  total: number;
}

const importPath = (brandId: string) =>
  `/brands/${encodeURIComponent(brandId)}/models/import`;

export const modelImportApi = {
  preview(
    files: File[],
    signal: AbortSignal,
    generateQr: boolean,
    fallbackBrandId?: string,
  ) {
    const form = new FormData();
    for (const file of files) form.append('files', file);
    form.append('generate_qr', String(generateQr));
    if (fallbackBrandId) form.append('fallback_brand_id', fallbackBrandId);
    return requestClient.post<ModelImportPreview>(
      '/models/import-preview',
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
  save(selection: ModelImportSelection, key: string) {
    return requestClient.post<ModelImportResult>('/models/import', selection, {
      headers: { 'Idempotency-Key': key },
      timeout: 120_000,
    });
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
