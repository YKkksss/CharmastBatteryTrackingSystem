import type { CatalogPage } from './catalog';

import { requestClient } from '#/api/request';

export type BulkDataset = 'batches' | 'full' | 'products';
export type BulkExportDataset = 'links' | BulkDataset;
export type BulkFormat = 'csv' | 'xlsx';
export type BulkWriteMode = 'create_drafts' | 'update_drafts';

export interface BulkExportSelection {
  brand_id?: string;
  dataset: BulkExportDataset;
  format: BulkFormat;
  manufacture_month?: string;
  model_id?: string;
  status?: string;
}

export interface BulkExchangeRun {
  artifacts: BulkArtifact[];
  created_at: string;
  dataset: BulkExportDataset;
  error: null | string;
  finished_at: null | string;
  format: BulkFormat;
  id: string;
  mode: BulkWriteMode | null;
  operation: 'export' | 'import';
  phase: string;
  status:
    | 'executing'
    | 'failed'
    | 'invalid'
    | 'pending'
    | 'ready'
    | 'succeeded'
    | 'validating';
  summary: {
    duplicates: number;
    invalid: number;
    processed: number;
    total: number;
    valid: number;
  };
  validation_digest: null | string;
  version: number;
}

export interface BulkArtifact {
  byte_size: number;
  expires_at: null | string;
  filename: string;
  id: 'data' | 'errors';
  media_type: string;
}

export interface BulkExchangeRow {
  issues: { code: string; field: string; message: string }[];
  outcome: 'duplicate' | 'invalid';
  sheet_name: string;
  source_row: number;
}

const base = '/bulk-exchange';
const imports = `${base}/imports`;
const runs = `${base}/runs`;

async function download(
  path: string,
  params?: Record<string, boolean | string>,
) {
  const response = await requestClient.get<{ data: Blob }>(path, {
    params,
    responseReturn: 'raw',
    responseType: 'blob',
    showErrorMessage: false,
  });
  return response.data;
}

export const bulkExchangeApi = {
  artifact(id: string, artifact: BulkArtifact['id']) {
    return download(`${runs}/${id}/artifacts/${artifact}`);
  },
  confirm(run: BulkExchangeRun, key: string) {
    return requestClient.post<BulkExchangeRun>(
      `${runs}/${run.id}/confirm`,
      { validation_digest: run.validation_digest },
      {
        headers: { 'Idempotency-Key': key, 'If-Match': `"${run.version}"` },
        showErrorMessage: false,
      },
    );
  },
  createExport(selection: BulkExportSelection, key: string) {
    return requestClient.post<BulkExchangeRun>(`${base}/exports`, selection, {
      headers: { 'Idempotency-Key': key },
      showErrorMessage: false,
    });
  },
  createImport(
    dataset: BulkDataset,
    format: BulkFormat,
    mode: BulkWriteMode,
    file: File,
    key: string,
  ) {
    return requestClient.post<BulkExchangeRun>(imports, file, {
      headers: {
        'Content-Type': 'application/octet-stream',
        'Idempotency-Key': key,
      },
      params: { dataset, format, mode },
      showErrorMessage: false,
    });
  },
  detail(id: string, signal: AbortSignal) {
    return requestClient.get<BulkExchangeRun>(`${runs}/${id}`, {
      showErrorMessage: false,
      signal,
    });
  },
  list(page: number, pageSize: number, signal: AbortSignal) {
    return requestClient.get<CatalogPage<BulkExchangeRun>>(runs, {
      params: { page, page_size: pageSize },
      showErrorMessage: false,
      signal,
    });
  },
  rows(id: string, page: number, pageSize: number, signal: AbortSignal) {
    return requestClient.get<CatalogPage<BulkExchangeRow>>(
      `${runs}/${id}/rows`,
      {
        params: { page, page_size: pageSize },
        showErrorMessage: false,
        signal,
      },
    );
  },
  template(dataset: BulkDataset, format: BulkFormat, example: boolean) {
    return download(`${base}/templates/${dataset}`, { example, format });
  },
};
