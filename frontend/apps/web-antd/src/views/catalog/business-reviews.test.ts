import type { BatchReview } from '#/api/core/batch-reviews';
import type { ModelQrReview, ModelQrReviewQuery } from '#/api/core/model-qr-reviews';
import type { ScanTemplateReview } from '#/api/core/scan-template-reviews';

import { describe, expect, it, vi } from 'vitest';

import { businessReviews } from './business-reviews';

function source<T>(times: number[]) {
  return vi.fn(async ({ page, page_size }: ModelQrReviewQuery, _signal: AbortSignal) => {
    const items = times.map((time) => ({
      id: String(time),
      submitted_at: new Date(time).toISOString(),
    })) as T[];
    return {
      items: items.slice((page - 1) * page_size, page * page_size),
      page_size,
      total: times.length,
    };
  });
}

describe('全部业务审核', () => {
  const signal = new AbortController().signal;
  const query = { brand_id: 'brand', mine: true, page: 2, page_size: 2, q: 'A' };
  it('按全局顺序分页，保留不同类型下的相同编号和筛选条件', async () => {
    const sources = {
      batch: source<BatchReview>([9, 8, 7]),
      modelQr: source<ModelQrReview>([7, 6]),
      template: source<ScanTemplateReview>([5]),
    };
    const result = await businessReviews(query, signal, sources);
    expect(result.total).toBe(6);
    expect(result.items.map((item) => item.rowKey)).toEqual(['batch:7', 'modelQr:7']);
    for (const load of Object.values(sources)) {
      expect(load).toHaveBeenCalledWith({ ...query, page: 1, page_size: 4 }, signal);
    }
  });

  it('已撤销仅查询二维码审核并保留服务端分页和筛选条件', async () => {
    const sources = {
      batch: source<BatchReview>([1]),
      modelQr: source<ModelQrReview>([9, 8, 7]),
      template: source<ScanTemplateReview>([2]),
    };
    const params = { ...query, status: 'cancelled' as const };
    const result = await businessReviews(params, signal, sources);
    expect(sources.batch).not.toHaveBeenCalled();
    expect(sources.template).not.toHaveBeenCalled();
    expect(sources.modelQr).toHaveBeenCalledWith(params, signal);
    expect(result.total).toBe(3);
    expect(result.items.map((item) => item.rowKey)).toEqual(['modelQr:7']);
  });

  it('空分类与超过单次查询上限的分页', async () => {
    const sources = {
      batch: source<BatchReview>([]),
      modelQr: source<ModelQrReview>(Array.from({ length: 102 }, (_, i) => 102 - i)),
      template: source<ScanTemplateReview>([]),
    };
    const result = await businessReviews({ ...query, page: 6, page_size: 20 }, signal, sources);
    expect(result.items.map((item) => item.id)).toEqual(['2', '1']);
    expect(sources.modelQr).toHaveBeenCalledTimes(2);
    expect(sources.batch).toHaveBeenCalledTimes(1);
  });

  it('任一分类请求失败都会提示加载错误', async () => {
    const sources = {
      batch: source<BatchReview>([]),
      modelQr: source<ModelQrReview>([1]),
      template: source<ScanTemplateReview>([]).mockRejectedValue(new Error('加载失败')),
    };
    await expect(businessReviews(query, signal, sources)).rejects.toThrow('加载失败');
  });
});
