import type { CatalogPage } from './catalog';

import { requestClient } from '#/api/request';

export interface BatchIntakeInput {
  batch_code: string;
  color_key: string;
  manufacture_month: string;
  model_key: string;
  owner_id?: string;
  row_no: number;
  usage_class: string;
}

export interface BatchIntakeRun {
  brand_id: string;
  id: string;
  status: 'invalid' | 'ready' | 'succeeded';
  summary: {
    duplicates: number;
    invalid: number;
    processed: number;
    total: number;
    valid: number;
  };
  validation_digest: string;
  version: number;
}

export interface BatchIntakeResult {
  batch_code: string;
  batch_id?: null | string;
  color_name?: null | string;
  existing_batch_id?: null | string;
  issues: { code: string; field: string; message: string }[];
  model_name?: null | string;
  outcome: 'applied' | 'duplicate' | 'invalid' | 'valid';
  source_row: number;
}

export const batchIntakeApi = {
  async template() {
    const response = await requestClient.get<{ data: Blob }>(
      '/bulk-templates/batches',
      {
        params: { format: 'csv', schema_version: 'v1' },
        responseReturn: 'raw',
        responseType: 'blob',
      },
    );
    return response.data;
  },
  validate(brandId: string, rows: BatchIntakeInput[], key: string) {
    return requestClient.post<BatchIntakeRun>(
      '/bulk-runs/imports',
      {
        brand_id: brandId,
        dataset: 'batches',
        format: 'form',
        mode: 'create_drafts',
        rows: rows.map(({ color_key, ...row }) => ({
          ...row,
          color_key: color_key.trim() || undefined,
        })),
        schema_version: 'v1',
      },
      { headers: { 'Idempotency-Key': key } },
    );
  },
  rows(id: string) {
    return requestClient.get<CatalogPage<BatchIntakeResult>>(
      `/bulk-runs/${id}/rows`,
      { params: { page: 1, page_size: 100 } },
    );
  },
  confirm(run: BatchIntakeRun, key: string) {
    return requestClient.post<BatchIntakeRun>(
      `/bulk-runs/${run.id}/confirm`,
      { validation_digest: run.validation_digest },
      { headers: { 'Idempotency-Key': key, 'If-Match': `"${run.version}"` } },
    );
  },
};
