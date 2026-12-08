import type { BatchUsage, CatalogPage } from '#/api/core/catalog';

import { requestClient } from '#/api/request';

export const maxQrBatches = 1000;

export interface BatchLink {
  batch_code: string;
  batch_id: string;
  blocked_reason: null | string;
  brand_id: string;
  brand_name: string;
  canonical_url: null | string;
  color_label: null | string;
  issued_at: null | string;
  manufacture_month: string;
  model_id: string;
  preprint_blocked_reason: null | string;
  preprint_host: null | string;
  preprinted_at: null | string;
  preview_png?: null | string;
  product_label: string;
  publication_id: null | string;
  qr_url: null | string;
  state: 'reserved' | 'serving' | 'tombstone' | 'unassigned';
  usage_class: BatchUsage;
  variant_id: null | string;
  verification_status: 'not_checked' | 'passed';
  verified_at: null | string;
}

interface BatchQrLink {
  link: BatchLink;
  preprint_run_id: null | string;
  single_run_id: null | string;
  test_only: boolean;
}

export type QrDelivery = 'package' | 'single';
export type QrPurpose = 'preprint' | 'publication';
interface PreprintOptions {
  confirmed_hosts: Record<string, string>;
  purpose: 'preprint';
}

export function canPreprintLink(
  link: BatchLink,
): link is BatchLink & { preprint_host: string } {
  return Boolean(link.preprint_host) && link.preprint_blocked_reason === null;
}

export function preprintOptions(rows: BatchLink[]): PreprintOptions {
  return {
    confirmed_hosts: Object.fromEntries(
      rows
        .filter(canPreprintLink)
        .map((row) => [row.batch_id, row.preprint_host]),
    ),
    purpose: 'preprint',
  };
}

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
  confirmed_hosts?: Record<string, string>;
  created_at: string;
  delivery: QrDelivery;
  expired: boolean;
  expires_at: null | string;
  id: string;
  last_error: null | string;
  processed: number;
  purpose: QrPurpose;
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
  sample_status?: 'failed' | 'not_sampled' | 'passed' | 'pending_publication';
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
    params: Record<string, boolean | number | string | undefined>,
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
  create(
    batchIds: string[],
    delivery: QrDelivery,
    key: string,
    options?: PreprintOptions,
  ) {
    return requestClient.post<{ resource_id: string }>(
      exportPath,
      {
        delivery,
        selection: { batch_ids: batchIds },
        ...options,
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
