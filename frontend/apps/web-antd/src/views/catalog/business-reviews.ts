import type { BatchReview, BatchReviewQuery } from '#/api/core/batch-reviews';
import type { ModelQrReview, ModelQrReviewQuery } from '#/api/core/model-qr-reviews';
import type { ScanTemplateReview } from '#/api/core/scan-template-reviews';

type Sources = {
  batch: BatchReview;
  modelQr: ModelQrReview;
  template: ScanTemplateReview;
};

type Loader<T, Query = BatchReviewQuery> = (
  query: Query,
  signal: AbortSignal,
) => Promise<{ items: T[]; page_size: number; total: number }>;

async function loadPrefix<K extends keyof Sources>(
  type: K,
  list: Loader<Sources[K]>,
  query: BatchReviewQuery,
  signal: AbortSignal,
) {
  const limit = query.page * query.page_size;
  const items: Sources[K][] = [];
  let total = 0;
  for (let page = 1; ; page++) {
    signal.throwIfAborted();
    const data = await list({ ...query, page, page_size: Math.min(limit, 100) }, signal);
    total = data.total;
    items.push(...data.items);
    if (!data.items.length || page * data.page_size >= Math.min(total, limit)) break;
  }
  return { items: items.map((item) => ({ ...item, type, rowKey: `${type}:${item.id}` })), total };
}

export async function businessReviews(
  query: ModelQrReviewQuery,
  signal: AbortSignal,
  sources: {
    batch: Loader<BatchReview>;
    modelQr: Loader<ModelQrReview, ModelQrReviewQuery>;
    template: Loader<ScanTemplateReview>;
  },
) {
  if (query.status === 'cancelled') {
    const { items, total } = await sources.modelQr(query, signal);
    return {
      items: items.map((item) => ({
        ...item,
        type: 'modelQr' as const,
        rowKey: `modelQr:${item.id}`,
      })),
      total,
    };
  }
  const [batch, qr, template] = await Promise.all([
    loadPrefix('batch', sources.batch, query, signal),
    loadPrefix('modelQr', sources.modelQr, query, signal),
    loadPrefix('template', sources.template, query, signal),
  ]);
  const start = (query.page - 1) * query.page_size;
  const items = [...batch.items, ...qr.items, ...template.items];
  items.sort((a, b) => Date.parse(b.submitted_at) - Date.parse(a.submitted_at));
  return {
    items: items.slice(start, start + query.page_size),
    total: batch.total + qr.total + template.total,
  };
}
