import type {
  BatchReviewDecision,
  BatchReviewQuery,
  BatchReviewStatus,
} from './batch-reviews';
import type {
  ScanTemplateImpact,
  ScanTemplateImpactResult,
} from './brand-page-template';
import type { ModelQrChange } from './model-qr';
import type { ScanLanguageProgress } from './scan-translations';

import { requestClient } from '#/api/request';

export interface ScanTemplateReview {
  activate_on_approval: boolean;
  brand_id: string;
  brand_name: string;
  can_decide: boolean;
  decided_at: null | string;
  decided_by_name: null | string;
  id: string;
  is_default: boolean;
  operation: 'activate' | 'content' | 'delete';
  reason: null | string;
  revision_id: null | string;
  revision_number: null | number;
  status: BatchReviewStatus;
  submitted_at: string;
  submitted_by_name: string;
  template_id: string;
  template_name: string;
  version: number;
}

export interface ScanTemplateReviewVersion {
  name: string;
  revision_id: null | string;
  version: null | number;
}

export type ScanTemplateComparison = {
  impact: null | ScanTemplateImpact;
  translation_progress: ScanLanguageProgress[];
} & (
  | { available: false }
  | {
      after: null | ScanTemplateReviewVersion;
      available: true;
      baseline: 'active' | 'approved' | 'selected';
      before: null | ScanTemplateReviewVersion;
      changes: ModelQrChange[];
      kind: 'activate' | 'create' | 'delete' | 'restore' | 'update';
      locale: string;
      materials: { label: string; value: string }[];
      materials_comparable: boolean;
      previous_translation_progress: ScanLanguageProgress[];
      restored_from_version: null | number;
      translation_changes: ModelQrChange[];
    }
);

export const scanTemplateReviewApi = {
  impact(id: string, signal: AbortSignal) {
    return requestClient.get<ScanTemplateImpactResult>(
      `/scan-template-reviews/${encodeURIComponent(id)}/impact`,
      { signal, showErrorMessage: false },
    );
  },
  comparison(id: string, signal: AbortSignal, locale?: string) {
    return requestClient.get<ScanTemplateComparison>(
      `/scan-template-reviews/${encodeURIComponent(id)}/comparison`,
      { params: { locale }, signal, showErrorMessage: false },
    );
  },
  list(params: BatchReviewQuery, signal: AbortSignal) {
    return requestClient.get<{
      items: ScanTemplateReview[];
      page: number;
      page_size: number;
      total: number;
    }>('/scan-template-reviews', { params, signal });
  },
  decide(
    review: ScanTemplateReview,
    decision: BatchReviewDecision,
    reason: string,
  ) {
    const brand = encodeURIComponent(review.brand_id);
    const template = encodeURIComponent(review.template_id);
    const id = encodeURIComponent(review.id);
    return requestClient.post(
      `/brands/${brand}/scan-template/templates/${template}/reviews/${id}/decision`,
      { decision, reason },
      {
        headers: { 'If-Match': `"${review.version}"` },
        showErrorMessage: false,
      },
    );
  },
};
