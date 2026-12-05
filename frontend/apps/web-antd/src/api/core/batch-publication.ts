import { requestClient } from '#/api/request';

export interface PublicationBlocker {
  code: string;
  languages?: string[];
  slot_key?: string;
}

export interface PublicationConfirmation {
  confirmed_at: string;
  draft_version: number;
  id: string;
  status: 'confirmed';
}

export interface PublicationProgress {
  active: {
    activated_at: string;
    confirmation_id: string;
    draft_version: number;
    generation: number;
    verified_at: null | string;
  } | null;
  job: {
    confirmation_id: string;
    job_id: null | string;
    last_error: null | string;
    state:
      | 'activated'
      | 'failed'
      | 'queued'
      | 'running'
      | 'superseded'
      | 'verified'
      | 'waiting';
    verification: {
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
    } | null;
  } | null;
}

export interface PublicationPreview {
  attachments: {
    available: boolean;
    description: string;
    display_name: string;
    file_id: string;
    file_version_id: string;
    media_type: string;
    slot_key: string;
    version_label: null | string;
    version_no: number;
  }[];
  basic_info: { key: string; value: string }[];
  blockers: PublicationBlocker[];
  brand_theme: {
    logo_file_id: null | string;
    official_website_url: null | string;
    primary_color: null | string;
  };
  confirmation: (PublicationConfirmation & { matches_preview: boolean }) | null;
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
  locale: string;
  page_content?: {
    sections: {
      key: string;
      number: string;
      rows: { href: null | string; label: string; value: string }[];
      title: string;
    }[];
    summary: Record<string, string>;
  };
  preview_digest: string;
  publication: PublicationProgress;
  public_url: null | string;
  required_languages: string[];
  template_revision_id: null | string;
  tls_expires_at: null | string;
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
};
