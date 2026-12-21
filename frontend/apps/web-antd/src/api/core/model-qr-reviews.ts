import type {
  BatchReviewDecision,
  BatchReviewQuery,
  BatchReviewStatus,
} from './batch-reviews';
import type { CatalogPage } from './catalog';
import type { ModelQrComparison } from './model-qr';

import { requestClient } from '#/api/request';

export type ModelQrReviewKind = 'content' | 'withdrawal';
export type ModelQrReviewQuery =
  | BatchReviewQuery
  | (Omit<BatchReviewQuery, 'status'> & { status: 'cancelled' });
export type ModelQrReviewProtection = 'downloaded' | 'exported' | 'published';
export type ModelQrReviewPublicationStatus =
  | 'previouslyPublished'
  | 'publicationFailed'
  | 'published'
  | 'publishing'
  | 'superseded'
  | 'withdrawalFailed'
  | 'withdrawing'
  | 'withdrawn';

export interface ModelQrReview {
  brand_id: string;
  brand_name: string;
  can_decide: boolean;
  decided_at: null | string;
  decided_name: null | string;
  id: string;
  model_id: string;
  model_name: string;
  qr_name: string;
  page_version: number;
  publication_error: null | string;
  publication_status: ModelQrReviewPublicationStatus | null;
  qr_id: string;
  reason: null | string;
  request_reason: null | string;
  review_kind: ModelQrReviewKind;
  status: BatchReviewStatus | 'cancelled';
  submitted_at: string;
  submitted_name: string;
  token: string;
  url: string;
}

export type ModelQrReviewDetail =
  | (ModelQrReview & { comparison: ModelQrComparison; locales?: string[]; review_kind: 'content' })
  | (ModelQrReview & {
      current_html: null | string;
      protection_reasons: ModelQrReviewProtection[];
      review_kind: 'withdrawal';
    });

const collection = '/model-qr-reviews';

export const modelQrReviewApi = {
  list(params: ModelQrReviewQuery, signal: AbortSignal) {
    return requestClient.get<CatalogPage<ModelQrReview>>(collection, {
      params,
      signal,
      showErrorMessage: false,
    });
  },
  detail(reviewId: string, signal: AbortSignal, locale?: string) {
    return requestClient.get<ModelQrReviewDetail>(`${collection}/${reviewId}`, {
      params: { locale },
      signal,
      showErrorMessage: false,
    });
  },
  decide(review: ModelQrReview, decision: BatchReviewDecision, reason: string) {
    const { brand_id, id, model_id, page_version, qr_id, review_kind } = review;
    const entry = `/brands/${brand_id}/models/${model_id}/qr-codes/${qr_id}`;
    const endpoint =
      review_kind === 'withdrawal' ? 'withdrawal-reviews' : 'reviews';
    return requestClient.post(
      `${entry}/${endpoint}/decision`,
      { decision, expected_review_id: id, ...(reason ? { reason } : {}) },
      { headers: { 'If-Match': `"${page_version}"` }, showErrorMessage: false },
    );
  },
};
