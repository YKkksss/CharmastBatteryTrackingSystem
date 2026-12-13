import type {
  PublicationPreview,
  PublicationProgress,
} from './batch-publication';

import { requestClient } from '#/api/request';

export type BatchReviewStatus = 'approved' | 'pending' | 'returned';
export type BatchReviewDecision = 'approve' | 'return';

interface FrozenVisibilityField {
  id?: string;
  label?: string;
  visible?: boolean;
}

interface FrozenVisibilitySection {
  custom?: FrozenVisibilityField[];
  fields?: FrozenVisibilityField[] | Record<string, FrozenVisibilityField>;
  groups?: Record<string, FrozenVisibilityField[]>;
  id?: string;
  title?: string;
  visible?: boolean;
}

export type ReviewSnapshot = Pick<
  PublicationPreview,
  | 'attachments'
  | 'basic_info'
  | 'brand_revision_id'
  | 'brand_theme'
  | 'draft_version'
  | 'identity'
  | 'layout_titles'
  | 'locale'
  | 'page_content'
  | 'public_url'
  | 'required_languages'
  | 'template_revision_id'
> & {
  source_data?: {
    product_content?: {
      basic_hidden?: string[];
      custom_sections?: FrozenVisibilitySection[];
      order?: string[];
      removed_sections?: string[];
      sections?: Record<string, FrozenVisibilitySection>;
    };
  };
};

export interface BatchReview {
  batch_id: string;
  brand_id: string;
  can_decide: boolean;
  confirmation_id: null | string;
  decided_at: null | string;
  decided_by: null | string;
  decided_name: null | string;
  decision_blocker: null | string;
  decision_reason: null | string;
  draft_version: number;
  id: string;
  identity: PublicationPreview['identity'];
  participants: { display_name: string; id: string }[];
  publication: null | PublicationProgress;
  status: BatchReviewStatus;
  submitted_at: string;
  submitted_by: string;
  submitted_name: string;
}

export interface BatchReviewDetail extends BatchReview {
  current: null | ReviewSnapshot;
  submitted: ReviewSnapshot;
}

export interface BatchReviewQuery {
  brand_id?: string;
  mine?: boolean;
  page: number;
  page_size: number;
  q?: string;
  status?: BatchReviewStatus;
}

function batchPath(brandId: string, batchId: string) {
  return `/brands/${encodeURIComponent(brandId)}/batches/${encodeURIComponent(batchId)}/reviews`;
}

export const batchReviewApi = {
  list(params: BatchReviewQuery, signal: AbortSignal) {
    return requestClient.get<{
      items: BatchReview[];
      page: number;
      page_size: number;
      total: number;
    }>('/batch-reviews', { params, signal });
  },
  detail(id: string, signal: AbortSignal) {
    return requestClient.get<BatchReviewDetail>(
      `/batch-reviews/${encodeURIComponent(id)}`,
      { signal },
    );
  },
  latest(brandId: string, batchId: string, signal: AbortSignal) {
    return requestClient.get<BatchReview | null>(
      `${batchPath(brandId, batchId)}/latest`,
      { signal },
    );
  },
  submit(
    brandId: string,
    batchId: string,
    preview: PublicationPreview,
    key: string,
    signal: AbortSignal,
  ) {
    return requestClient.post<BatchReview>(
      batchPath(brandId, batchId),
      { preview_digest: preview.preview_digest },
      {
        headers: {
          'Idempotency-Key': key,
          'If-Match': `"${preview.draft_version}"`,
        },
        signal,
      },
    );
  },
  decide(
    id: string,
    decision: BatchReviewDecision,
    reason: string,
    currentConfirmationId: null | string,
    signal: AbortSignal,
  ) {
    return requestClient.post<BatchReview>(
      `/batch-reviews/${encodeURIComponent(id)}/decision`,
      {
        current_confirmation_id: currentConfirmationId,
        decision,
        ...(reason ? { reason } : {}),
      },
      { signal },
    );
  },
};
