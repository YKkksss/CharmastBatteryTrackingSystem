import type { CatalogPage } from './catalog';
import type { ContentDraft, ContentInput } from './product-content';

import { requestClient } from '#/api/request';

export interface ModelQr {
  can_decide?: boolean;
  created_at: string;
  error?: null | string;
  id: string;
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

const collection = (brand: string, model: string) =>
  `/brands/${brand}/models/${model}/qr-codes`;
const entry = (brand: string, model: string, id: string) =>
  `${collection(brand, model)}/${id}`;
const versionHeader = (version: number) => ({ 'If-Match': `"${version}"` });

export const modelQrApi = {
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
