import type { BatchBasicInfo } from './catalog';
import type { ContentSection, ProductContent } from './product-content';

import { requestClient } from '#/api/request';

interface ModelImportSource {
  filename: string;
  row: number;
  sheet: string;
}

export interface ModelImportInput extends ModelImportSource {
  basic_info: BatchBasicInfo;
  brand_model: string;
  content: Omit<Partial<ProductContent>, 'sections'> & {
    sections?: Record<string, Partial<ContentSection>>;
  };
  factory_model: string;
  locale: 'en' | 'zh-CN';
}

export interface ModelImportIssue extends ModelImportSource {
  errors: string[];
}

export interface ModelImportPreviewRow extends ModelImportInput {
  brand_hint?: string;
  errors: string[];
  warnings: string[];
}

interface ModelImportPreview {
  files: { error?: null | string; filename: string }[];
  items: ModelImportPreviewRow[];
}

interface ModelImportResult {
  items: (ModelImportSource & {
    brand_model: string;
    factory_model: string;
    model_id: string;
  })[];
  total: number;
}

const importPath = (brandId: string) =>
  `/brands/${encodeURIComponent(brandId)}/models/import`;

export const modelImportApi = {
  preview(brandId: string, files: File[], signal: AbortSignal) {
    const form = new FormData();
    for (const file of files) form.append('files', file);
    return requestClient.post<ModelImportPreview>(
      `${importPath(brandId)}-preview`,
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
  const failure = error as {
    response?: { data?: { details?: { items?: ModelImportIssue[] } } };
  } | null;
  const items = failure?.response?.data?.details?.items;
  return Array.isArray(items) ? items : undefined;
}
