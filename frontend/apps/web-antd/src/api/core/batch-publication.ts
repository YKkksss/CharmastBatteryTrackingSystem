import type { ReviewSnapshot } from './batch-reviews';

import { requestClient } from '#/api/request';

export interface PublicationBlocker {
  code: string;
  key?: string;
  label?: string;
  languages?: string[];
  section?: string;
  section_label?: string;
  slot_key?: string;
}

export interface PublicationConfirmation {
  confirmed_at: string;
  draft_version: number;
  id: string;
  status: 'confirmed';
}

export interface PublicationProgress {
  active: null | {
    activated_at: string;
    confirmation_id: string;
    draft_version: number;
    generation: number;
    verified_at: null | string;
  };
  job: null | {
    confirmation_id: string;
    job_id: null | string;
    kind?: 'emergency' | 'review' | 'rollback';
    last_error: null | string;
    state:
      | 'activated'
      | 'failed'
      | 'queued'
      | 'running'
      | 'superseded'
      | 'verified'
      | 'waiting';
    verification: null | {
      checked_at: string;
      fallback?: 'previous' | 'unpublished';
      file_count?: number;
      http_status?: null | number;
      languages?: string[];
      resource?: {
        kind: 'attachment' | 'language' | 'logo' | 'page';
        language?: string;
        slot_key?: string;
      };
    };
  };
}

export interface PublicationPreview {
  attachments: {
    available: boolean;
    description: string;
    display_name: string;
    external_url?: null | string;
    file_id: null | string;
    file_version_id: null | string;
    media_type: string;
    original_filename?: string;
    sha256?: string;
    slot_key: string;
    version_label: null | string;
    version_no: number;
  }[];
  basic_info: { key: string; value: string }[];
  blockers: PublicationBlocker[];
  brand_revision_id: null | string;
  brand_theme: {
    logo_file_id: null | string;
    official_website_url: null | string;
    primary_color: null | string;
  };
  confirmation: null | (PublicationConfirmation & { matches_preview: boolean });
  draft_revision_id: string;
  draft_version: number;
  identity: {
    batch_code: string;
    brand_name: null | string;
    color: string;
    manufacture_month: string;
    model: string;
    usage_class: 'production' | 'test';
  };
  layout_titles?: { h1?: string; title?: string };
  locale: string;
  page_content?: {
    sections: {
      key: string;
      number: string;
      rows: {
        href: null | string;
        key?: string;
        label: string;
        value: string;
      }[];
      title: string;
    }[];
    summary: Record<string, string>;
  };
  preview_digest: string;
  publication: PublicationProgress;
  public_url: null | string;
  required_languages: string[];
  review_required: boolean;
  template_revision_id: null | string;
  tls_expires_at: null | string;
}

export interface PublicationHistoryItem {
  activated_at: string;
  active: boolean;
  actor_name: null | string;
  confirmed_at: string;
  confirmed_by: string;
  draft_version: number;
  generation: number;
  id: string;
  kind: 'publish' | 'rollback';
  reason: null | string;
  rollback_source_id: null | string;
  verified_at: string;
}

export interface PublicationHistory {
  active_generation: null | number;
  items: PublicationHistoryItem[];
  job: PublicationProgress['job'];
  page: number;
  page_size: number;
  public_url: null | string;
  review_required: boolean;
  total: number;
}

function batchPath(brandId: string, batchId: string) {
  return `/brands/${encodeURIComponent(brandId)}/batches/${encodeURIComponent(batchId)}`;
}

export const publicationApi = {
  preview(brandId: string, batchId: string, signal: AbortSignal) {
    return requestClient.get<PublicationPreview>(
      `${batchPath(brandId, batchId)}/publication-preview`,
      { signal },
    );
  },
  confirm(
    brandId: string,
    batchId: string,
    preview: PublicationPreview,
    reason: string,
    key: string,
    signal: AbortSignal,
  ) {
    return requestClient.post<PublicationConfirmation>(
      `${batchPath(brandId, batchId)}/confirm-publish`,
      {
        materials_confirmed: true,
        preview_digest: preview.preview_digest,
        reason,
      },
      {
        headers: {
          'Idempotency-Key': key,
          'If-Match': `"${preview.draft_version}"`,
        },
        signal,
      },
    );
  },
  retry(
    brandId: string,
    batchId: string,
    confirmationId: string,
    signal: AbortSignal,
  ) {
    const path = batchPath(brandId, batchId);
    return requestClient.post<PublicationProgress>(
      `${path}/publication-confirmations/${encodeURIComponent(confirmationId)}/retry`,
      undefined,
      { signal },
    );
  },
  history(
    brandId: string,
    batchId: string,
    page: number,
    size: number,
    signal: AbortSignal,
  ) {
    return requestClient.get<PublicationHistory>(
      `${batchPath(brandId, batchId)}/publication-history`,
      { params: { page, page_size: size }, signal },
    );
  },
  historyDetail(
    brandId: string,
    batchId: string,
    releaseId: string,
    signal: AbortSignal,
  ) {
    return requestClient.get<{
      release: PublicationHistoryItem;
      snapshot: ReviewSnapshot;
    }>(
      `${batchPath(brandId, batchId)}/publication-history/${encodeURIComponent(releaseId)}`,
      { signal },
    );
  },
  rollback(
    brandId: string,
    batchId: string,
    releaseId: string,
    expectedGeneration: number,
    reason: string,
    key: string,
    signal: AbortSignal,
  ) {
    const path = batchPath(brandId, batchId);
    return requestClient.post<{ publication: PublicationProgress }>(
      `${path}/publication-history/${encodeURIComponent(releaseId)}/rollback`,
      { expected_generation: expectedGeneration, reason },
      { headers: { 'Idempotency-Key': key }, signal },
    );
  },
};
