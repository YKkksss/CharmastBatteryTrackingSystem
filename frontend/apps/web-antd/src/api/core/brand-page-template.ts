import type { BatchAttachment, BatchAttachmentInput } from './files';
import type { ProductContent } from './product-content';

import { requestClient } from '#/api/request';

export const scanPageColorKeys = [
  'heading',
  'section_heading',
  'table_header_background',
  'table_header_text',
  'table_border',
  'table_background',
] as const;

export type ScanPageColorKey = (typeof scanPageColorKeys)[number];
export type ScanPageVariant = 'brand_default' | 'single_column' | 'wide';

export interface ScanDefaultField {
  id: string;
  label: string;
  value: string;
  visible: boolean;
}

export interface ScanSectionDefaults {
  field_values?: Record<string, string>;
  items: ScanDefaultField[];
  title: string;
}

export type ScanContentDefaults = Record<string, ScanSectionDefaults>;

export interface ScanPageLayout {
  attachment_order?: string[];
  colors?: Partial<Record<ScanPageColorKey, string>>;
  content_defaults?: ScanContentDefaults;
  default_attachments?: BatchAttachment[];
  field_order?: Record<string, string[]>;
  h1?: string;
  hidden_attachments?: string[];
  hidden_fields?: Record<string, string[]>;
  hidden_rows?: Record<string, string[]>;
  hidden_sections?: string[];
  home_url?: string;
  home_visible?: boolean;
  required_fields?: Record<string, string[]>;
  row_order?: Record<string, string[]>;
  section_order?: string[];
  title?: string;
  variant?: ScanPageVariant;
}

export type ScanPageTitles = Pick<ScanPageLayout, 'h1' | 'title'>;

export interface ScanLayoutSample {
  attachments: Pick<
    BatchAttachmentInput,
    'display_name' | 'role' | 'slot_key'
  >[];
  content: Partial<ProductContent>;
}

export interface TemplatePreview {
  fallback?: 'english' | 'original' | 'source' | null;
  html: string;
  layout_sample: ScanLayoutSample;
  locales?: string[];
  rendered_locale?: string;
  requested_locale?: string;
}

export type BrandTemplateOperation = 'activate' | 'content' | 'delete';

export interface ScanTemplateImpact {
  affects_future_codes: boolean;
  brand_id: string;
  brand_name: string;
  existing_pages_updated: number;
  models: { brand_model: string; id: string }[];
  operation: BrandTemplateOperation;
}

export interface ScanTemplateImpactResult {
  digest?: string;
  impact: null | ScanTemplateImpact;
}

export interface NamedBrandTemplateReview {
  activate_on_approval: boolean;
  can_decide: boolean;
  id: string;
  operation: BrandTemplateOperation;
  reason: null | string;
  status: 'pending' | 'returned';
}

export interface NamedBrandPageTemplate {
  active: null | ScanPageLayout;
  active_revision_id: null | string;
  approved: null | ScanPageLayout;
  approved_revision_id: null | string;
  draft: null | ScanPageLayout;
  draft_restored_from_revision_number: null | number;
  id: string;
  is_active: boolean;
  is_archived: boolean;
  is_default: boolean;
  name: string;
  review: NamedBrandTemplateReview | null;
  version: number;
}

export interface BrandTemplateRevision {
  decided_by_name: null | string;
  decided_at: null | string;
  effective_at: null | string;
  id: string;
  is_active: boolean;
  reason: null | string;
  restored_by_name: null | string;
  restored_from_revision_number: null | number;
  revision_number: number;
  status: 'approved' | 'pending' | 'returned';
  submitted_at: string;
  submitted_by_name: null | string;
}

const base = (brand: string) =>
  `/brands/${encodeURIComponent(brand)}/scan-template`;
const templatePath = (brand: string, templateId: string) =>
  `${base(brand)}/templates/${encodeURIComponent(templateId)}`;
const revision = (version: number) => ({
  headers: { 'If-Match': `"${version}"` },
  showErrorMessage: false,
});

export const brandPageTemplateApi = {
  impact(
    brand: string,
    operation: BrandTemplateOperation,
    activateOnApproval: boolean,
    signal: AbortSignal,
  ) {
    return requestClient.get<ScanTemplateImpactResult>(
      `${base(brand)}/review-impact`,
      {
        params: { operation, activate_on_approval: activateOnApproval },
        signal,
        showErrorMessage: false,
      },
    );
  },
  list(brand: string, signal?: AbortSignal) {
    return requestClient.get<{
      content_defaults?: ScanContentDefaults;
      items: NamedBrandPageTemplate[];
    }>(`${base(brand)}/templates`, { signal, showErrorMessage: false });
  },
  create(brand: string, name: string, layout: ScanPageLayout) {
    return requestClient.post<NamedBrandPageTemplate>(
      `${base(brand)}/templates`,
      { name, layout },
      { showErrorMessage: false },
    );
  },
  save(
    brand: string,
    templateId: string,
    layout: ScanPageLayout,
    version: number,
  ) {
    return requestClient.put<NamedBrandPageTemplate>(
      templatePath(brand, templateId),
      { layout },
      revision(version),
    );
  },
  preview(
    brand: string,
    layout: ScanPageLayout,
    signal: AbortSignal,
    sampleQrId?: string,
    locale?: string,
    templateId?: string,
  ) {
    return requestClient.post<TemplatePreview>(
      `${base(brand)}/preview`,
      { layout, sample_qr_id: sampleQrId, template_id: templateId },
      { params: { locale }, signal, showErrorMessage: false },
    );
  },
  history(brand: string, templateId: string, signal: AbortSignal) {
    return requestClient.get<{ items: BrandTemplateRevision[] }>(
      `${templatePath(brand, templateId)}/revisions`,
      { signal, showErrorMessage: false },
    );
  },
  previewRevision(
    brand: string,
    revisionId: string,
    signal: AbortSignal,
    sampleQrId?: string,
    locale?: string,
  ) {
    return requestClient.post<TemplatePreview>(
      `${base(brand)}/revisions/${encodeURIComponent(revisionId)}/preview`,
      { sample_qr_id: sampleQrId },
      { params: { locale }, signal, showErrorMessage: false },
    );
  },
  restore(
    brand: string,
    templateId: string,
    revisionId: string,
    version: number,
    replace: boolean,
  ) {
    return requestClient.post<NamedBrandPageTemplate>(
      `${templatePath(brand, templateId)}/revisions/${encodeURIComponent(revisionId)}/restore`,
      { replace_draft: replace },
      revision(version),
    );
  },
  submit(
    brand: string,
    templateId: string,
    version: number,
    operation: BrandTemplateOperation,
    activateOnApproval = false,
    impactDigest?: string,
  ) {
    return requestClient.post<NamedBrandPageTemplate>(
      `${templatePath(brand, templateId)}/reviews`,
      {
        operation,
        activate_on_approval: activateOnApproval,
        impact_digest: impactDigest,
      },
      revision(version),
    );
  },
  decide(
    brand: string,
    templateId: string,
    reviewId: string,
    version: number,
    body: { decision: 'approve' | 'return'; reason: string },
  ) {
    return requestClient.post<NamedBrandPageTemplate>(
      `${templatePath(brand, templateId)}/reviews/${encodeURIComponent(reviewId)}/decision`,
      body,
      revision(version),
    );
  },
};
