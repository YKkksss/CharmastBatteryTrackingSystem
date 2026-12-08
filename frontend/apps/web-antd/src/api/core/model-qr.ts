import type { CatalogPage } from './catalog';
import type { ContentDraft, ContentInput } from './product-content';

import { requestClient } from '#/api/request';

export type ModelQrExportStatus = 'failed' | 'queued' | 'running' | 'succeeded';

export interface ModelQr {
  can_decide?: boolean;
  created_at: string;
  error?: null | string;
  id: string;
  export_status?: ModelQrExportStatus | null;
  last_verified_at?: null | string;
  image_url?: string;
  published_at: null | string;
  review_reason?: null | string;
  review_required?: boolean;
  review_status?: 'approved' | 'pending' | 'returned' | null;
  status: 'draft' | 'failed' | 'published' | 'publishing';
  token: string;
  unpublished_changes: boolean;
  url: string;
  version: number;
}

export interface GlobalModelQr extends ModelQr {
  brand_code: string;
  brand_id: string;
  brand_name: string;
  model_id: string;
  model_name: string;
}

const collection = (brand: string, model: string) =>
  `/brands/${brand}/models/${model}/qr-codes`;
const entry = (brand: string, model: string, id: string) =>
  `${collection(brand, model)}/${id}`;
const versionHeader = (version: number) => ({ 'If-Match': `"${version}"` });

export const modelQrApi = {
  globalList(
    params: { brand_id?: string; model_id?: string; page: number; page_size: number; q?: string },
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<GlobalModelQr>>('/model-qr-codes', {
      params,
      signal,
    });
  },
  createExport(qrIds: string[], key: string, signal: AbortSignal) {
    return requestClient.post<{ resource_id: string }>(
      '/bulk-runs/qr-exports',
      { delivery: 'package', selection: { qr_ids: qrIds } },
      { headers: { 'Idempotency-Key': key }, signal },
    );
  },
  thumbnail(brand: string, model: string, id: string) {
    const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
    return base + entry(brand, model, id) + '/thumbnail';
  },
  list(
    brand: string,
    model: string,
    page: number,
    size: number,
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<ModelQr>>(collection(brand, model), {
      params: { page, page_size: size },
      signal,
    });
  },
  create(brand: string, model: string, key: string) {
    return requestClient.post<ModelQr>(
      collection(brand, model),
      {},
      {
        headers: { 'Idempotency-Key': key },
      },
    );
  },
  content(brand: string, model: string, id: string, signal: AbortSignal) {
    return requestClient.get<ContentDraft>(
      `${entry(brand, model, id)}/content`,
      {
        signal,
      },
    );
  },
  image(brand: string, model: string, id: string, signal: AbortSignal) {
    return requestClient.get<{ image_url: string }>(
      `${entry(brand, model, id)}/image`,
      { signal },
    );
  },
  download(brand: string, model: string, id: string, format: 'png' | 'svg') {
    const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
    return `${base}${entry(brand, model, id)}/download/${format}`;
  },
  savedPreview(brand: string, model: string, id: string, signal: AbortSignal) {
    return requestClient.get<{ html: string }>(
      `${entry(brand, model, id)}/preview`,
      { signal },
    );
  },
  save(
    brand: string,
    model: string,
    id: string,
    version: number,
    input: ContentInput,
  ) {
    return requestClient.put<ContentDraft>(
      `${entry(brand, model, id)}/content`,
      input,
      { headers: versionHeader(version) },
    );
  },
  preview(
    brand: string,
    model: string,
    id: string,
    input: ContentInput,
    signal: AbortSignal,
  ) {
    return requestClient.post<{ html: string }>(
      `${entry(brand, model, id)}/content/preview`,
      input,
      { signal },
    );
  },
  publish(brand: string, model: string, qr: ModelQr) {
    return requestClient.post<ModelQr>(
      `${entry(brand, model, qr.id)}/publish`,
      {},
      { headers: versionHeader(qr.version) },
    );
  },
  submit(brand: string, model: string, qr: ModelQr) {
    return requestClient.post<ModelQr>(
      `${entry(brand, model, qr.id)}/reviews`,
      {},
      { headers: versionHeader(qr.version) },
    );
  },
  decide(
    brand: string,
    model: string,
    qr: ModelQr,
    decision: 'approve' | 'return',
    reason: string,
  ) {
    return requestClient.post<ModelQr>(
      `${entry(brand, model, qr.id)}/reviews/decision`,
      { decision, ...(reason ? { reason } : {}) },
      { headers: versionHeader(qr.version) },
    );
  },
  remove(brand: string, model: string, qr: ModelQr) {
    return requestClient.delete(entry(brand, model, qr.id), {
      headers: versionHeader(qr.version),
      responseReturn: 'raw',
    });
  },
};
