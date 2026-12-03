import { requestClient } from '#/api/request';

interface BatchDeletionPreview {
  batch: {
    batch_code: string;
    brand_model: string;
    brand_name: string;
    canonical_url: null | string;
    color_name: string;
    manufacture_month: string;
    usage_class: 'production' | 'test';
  };
  blocker: null | string;
  eligible: boolean;
  has_reserved_address: boolean;
  version: number;
}

function endpoint(brand: string, batch: string) {
  return `/brands/${encodeURIComponent(brand)}/batches/${encodeURIComponent(batch)}/delete-test`;
}

export function readBatchDeletion(
  brand: string,
  batch: string,
  signal: AbortSignal,
) {
  return requestClient.get<BatchDeletionPreview>(endpoint(brand, batch), {
    signal,
  });
}

export function confirmBatchDeletion(
  brand: string,
  batch: string,
  version: number,
  reason: string,
  requestKey: string,
  signal: AbortSignal,
) {
  return requestClient.post<void>(
    endpoint(brand, batch),
    { confirm_delete: true, reason },
    {
      headers: { 'Idempotency-Key': requestKey, 'If-Match': `"${version}"` },
      responseReturn: 'body',
      signal,
    },
  );
}
