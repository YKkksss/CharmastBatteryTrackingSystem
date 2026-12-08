import { requestClient } from '#/api/request';

export type ModelQuickImportSource = (
  | { column: string; row?: never }
  | { column?: never; row: number }
) & {
  filename: string;
  sheet: string;
};

interface ModelQuickImportFields {
  brand_hint: string;
  brand_id: string;
  brand_model: string;
  generate_qr: boolean;
}

export type ModelQuickImportItem = ModelQuickImportFields &
  ModelQuickImportSource;

export type ModelQuickImportPreviewRow = ModelQuickImportSource &
  Omit<ModelQuickImportFields, 'brand_id'> & {
    brand_id?: null | string;
    brand_name?: null | string;
    errors: string[];
    existing_model_id?: null | string;
    planned_qr_count: number;
    skipped_duplicate: boolean;
  };

export interface ModelQuickImportPreview {
  files: { error?: null | string; filename: string }[];
  items: ModelQuickImportPreviewRow[];
  planned_qr_count: number;
  skipped_duplicates: number;
}

export type ModelQuickImportResultRow = ModelQuickImportSource & {
  brand_id: string;
  brand_model: string;
  model_id: string;
  qr_id?: null | string;
  qr_token?: null | string;
  qr_url?: null | string;
  reused_model: boolean;
};

export interface ModelQuickImportResult {
  created_qrs: number;
  items: ModelQuickImportResultRow[];
  skipped_duplicates: number;
  total: number;
}

export const modelQuickImportApi = {
  preview(files: File[], signal: AbortSignal) {
    const form = new FormData();
    for (const file of files) form.append('files', file);
    return requestClient.post<ModelQuickImportPreview>(
      '/models/quick-import-preview',
      form,
      {
        headers: { 'Content-Type': 'multipart/form-data' },
        signal,
        timeout: 120_000,
      },
    );
  },
  save(items: ModelQuickImportItem[], key: string) {
    return requestClient.post<ModelQuickImportResult>(
      '/models/quick-import',
      { items },
      {
        headers: { 'Idempotency-Key': key },
        timeout: 120_000,
      },
    );
  },
};

export function modelQuickImportRowKey(row: ModelQuickImportSource) {
  return JSON.stringify([row.filename, row.sheet, row.row ?? row.column]);
}
