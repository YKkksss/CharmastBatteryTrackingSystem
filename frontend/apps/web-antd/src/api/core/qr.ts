import type { CatalogPage } from '#/api/core/catalog';

import { requestClient } from '#/api/request';

export const maxQrBatches = 1000;

export interface BatchLink {
  batch_code: string;
  batch_id: string;
  blocked_reason: null | string;
  brand_id: string;
  brand_name: string;
  canonical_url: null | string;
  color_label: string;
  issued_at: null | string;
  manufacture_month: string;
  model_id: string;
  product_label: string;
  publication_id: null | string;
  qr_url: null | string;
  state: 'reserved' | 'serving' | 'tombstone' | 'unassigned';
  variant_id: string;
  verification_status: 'not_checked' | 'passed';
  verified_at: null | string;
}

interface BatchQrLink {
  link: BatchLink;
  single_run_id: null | string;
  test_only: boolean;
}

export type QrDelivery = 'package' | 'single';
type QrArtifactId =
  | 'batch.png'
  | 'batch.svg'
  | 'manifest.csv'
  | 'qr-export.zip';

interface QrArtifact {
  byte_size: number;
  filename: string;
  id: QrArtifactId;
  sha256: string;
}

export interface QrExportRun {
  artifacts: QrArtifact[];
  attempts: number;
  batch_ids: string[];
  created_at: string;
  delivery: QrDelivery;
  expired: boolean;
  expires_at: null | string;
  id: string;
  last_error: null | string;
  processed: number;
  state: 'failed' | 'queued' | 'running' | 'succeeded';
  test_only: boolean;
  total: number;
}

export interface QrItem {
  batch_code?: string;
  batch_id: string;
  brand?: string;
  color?: string;
  error?: string;
  model?: string;
  online_error?: string;
  png_status?: 'failed' | 'passed';
  sample_status?: 'failed' | 'not_sampled' | 'passed';
  svg_status?: 'failed' | 'passed';
  url?: string;
}

const exportPath = '/bulk-runs/qr-exports';
const runPath = (id: string) => '/bulk-runs/' + encodeURIComponent(id);

function artifactUrl(id: string, file: QrArtifactId) {
  const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
  return base + runPath(id) + '/qr-artifacts/' + encodeURIComponent(file);
}

export const qrApi = {
  links(
    params: Record<string, number | string | undefined>,
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<BatchLink> & { test_only: boolean }>(
      '/batch-links',
      { params, signal },
    );
  },
  link(batchId: string, signal: AbortSignal) {
    return requestClient.get<BatchQrLink>(
      '/batch-links/' + encodeURIComponent(batchId),
      { signal },
    );
  },
  create(batchIds: string[], delivery: QrDelivery, key: string) {
    return requestClient.post<{ resource_id: string }>(
      exportPath,
      {
        delivery,
        selection: { batch_ids: batchIds },
      },
      { headers: { 'Idempotency-Key': key } },
    );
  },
  run(id: string, signal: AbortSignal) {
    return requestClient.get<QrExportRun>(
      exportPath + '/' + encodeURIComponent(id),
      { signal },
    );
  },
  items(
    id: string,
    params: { page: number; page_size: number },
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<QrItem>>(runPath(id) + '/qr-items', {
      params,
      signal,
    });
  },
  artifact: artifactUrl,
  preview(id: string) {
    return artifactUrl(id, 'batch.png') + '?preview=true';
  },
};
