import type { ScanPageTitles } from './brand-page-template';
import type { CatalogPage } from './catalog';
import type { BatchAttachment } from './files';
import type { ContentDraft, ContentInput } from './product-content';
import type { ScanLanguageProgress } from './scan-translations';

import { requestClient } from '#/api/request';

export const modelQrExportFormats = ['xlsx', 'svg', 'pdf', 'png'] as const;
export type ModelQrExportFormat = (typeof modelQrExportFormats)[number];
export const modelQrOutputSizes = ['6.5', '7.5', '9', '10'] as const;
export type ModelQrOutputSize = (typeof modelQrOutputSizes)[number];
export type ModelQrExportStatus = 'failed' | 'queued' | 'running' | 'succeeded';

export type ModelQrContentDraft = ContentDraft & {
  template_revision_id?: null | string;
  title_overrides?: ScanPageTitles;
};

export type ModelQrContentInput = ContentInput & {
  title_overrides?: ScanPageTitles;
};
export type ScanContentFormat = 'csv' | 'xlsx';
export type ModelQrImportPreview = Omit<ModelQrContentInput, 'attachments'> & {
  attachments: BatchAttachment[];
};

export interface MissingScanField {
  key: string;
  label: string;
  section: string;
  section_label: string;
}

export interface ModelQrRelease {
  active: boolean;
  id: string;
  published_at: string;
  rollback_source_id: null | string;
  version: number;
}

export interface ModelQrChange {
  after: null | string;
  before: null | string;
  field: string;
  section: string;
}

export interface ModelQrLanguageChange {
  locale: string;
  status: 'added' | 'modified' | 'removed' | 'unchanged';
}

export interface ModelQrComparison {
  changes: ModelQrChange[];
  current_html: null | string;
  current_version: null | number;
  language_changes: ModelQrLanguageChange[];
  locale: string;
  locales: string[];
  proposed_html: null | string;
  proposed_version: number;
  translation_progress?: ScanLanguageProgress[];
}

export interface ModelQrGenerationVerification {
  image_standard: string;
  png_sha256: string;
  qr_version: number;
  svg_sha256: string;
  verified_at: string;
}

export interface CopyOption {
  qr_id: string;
  qr_name: string;
  published_version: null | number;
  draft_version: null | number;
  release_id: null | string;
}

export interface QrBasicInfo {
  po_number: null | string;
  qr_name: string;
  requested_quantity: null | number;
  sn_code: null | string;
}

export interface QrCreation extends QrBasicInfo {
  source?: { qr_id: string; release_id?: string; version: number };
}

export interface ModelQr extends QrBasicInfo {
  basic_version: number;
  brand_id: string;
  model_id: string;
  can_cancel_review?: boolean;
  can_decide?: boolean;
  created_at: string;
  created_by?: null | string;
  created_by_name?: null | string;
  error?: null | string;
  id: string;
  export_status?: ModelQrExportStatus | null;
  generation_verification?: ModelQrGenerationVerification | null;
  last_verified_at?: null | string;
  image_url?: string;
  published_at: null | string;
  retry_publication_job_id?: null | string;
  review_id?: null | string;
  review_reason?: null | string;
  review_required?: boolean;
  review_status?: 'approved' | 'cancelled' | 'pending' | 'returned' | null;
  status: 'draft' | 'failed' | 'published' | 'publishing';
  token: string;
  unpublished_changes: boolean;
  url: string;
  version: number;
  withdrawal_can_decide?: boolean;
  withdrawal_can_request?: boolean;
  withdrawal_job_error?: null | string;
  withdrawal_job_status?: ModelQrExportStatus | null;
  withdrawal_required?: boolean;
  withdrawal_review_id?: null | string;
  withdrawal_review_reason?: null | string;
  withdrawal_review_status?: 'approved' | 'pending' | 'returned' | null;
}

export interface ModelQrBatchCreateResult {
  items: ModelQr[];
  total: number;
}

export interface GlobalModelQr extends ModelQr {
  factory_model?: string | null;
  brand_code: string;
  brand_id: string;
  brand_name: string;
  model_id: string;
  model_name: string;
}

export interface ModelQrModelOption {
  factory_model?: string | null;
  brand_code: string;
  brand_id: string;
  brand_name: string;
  brand_model: string;
  id: string;
}

const collection = (brand: string, model: string) =>
  `/brands/${brand}/models/${model}/qr-codes`;
const entry = (brand: string, model: string, id: string) =>
  `${collection(brand, model)}/${id}`;
const versionHeader = (version: number) => ({ 'If-Match': `"${version}"` });

export const modelQrApi = {
  globalList(
    params: {
      brand_id?: string;
      model_id?: string;
      page: number;
      page_size: number;
      q?: string;
    },
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<GlobalModelQr>>('/model-qr-codes', {
      params,
      signal,
    });
  },
  modelOptions(
    params: { brand_id?: string; page: number; page_size: number; q?: string },
    signal?: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<ModelQrModelOption>>(
      '/model-qr-model-options',
      { params, signal },
    );
  },
  createExport(
    qrIds: string[],
    formats: readonly ModelQrExportFormat[],
    size: ModelQrOutputSize,
    key: string,
    signal?: AbortSignal,
  ) {
    return requestClient.post<{ resource_id: string }>(
      '/bulk-runs/qr-exports',
      { delivery: 'package', formats, size, selection: { qr_ids: qrIds } },
      { headers: { 'Idempotency-Key': key }, signal },
    );
  },
  thumbnail(brand: string, model: string, id: string) {
    const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
    return base + entry(brand, model, id) + '/thumbnail';
  },
  list(
    brand: string,
    model: string,
    page: number,
    size: number,
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<ModelQr>>(collection(brand, model), {
      params: { page, page_size: size },
      signal,
    });
  },
  copyOptions(brand: string, model: string) {
    return requestClient.get<CopyOption[]>(`${collection(brand, model)}/copy-options`);
  },
  updateBasicInfo(qr: ModelQr, fields: QrBasicInfo) {
    return requestClient.request(`${entry(qr.brand_id, qr.model_id, qr.id)}/name`, {
      method: 'PATCH',
      data: {
        ...fields,
        basic_version: qr.basic_version,
        previous_name: qr.qr_name,
      },
    });
  },
  create(brand: string, model: string, key: string, body: QrCreation) {
    return requestClient.post<ModelQr>(
      collection(brand, model),
      body,
      {
        headers: { 'Idempotency-Key': key },
      },
    );
  },
  bulkTemplate(brand: string, model: string) {
    const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
    return `${base}${collection(brand, model)}/bulk-template.xlsx`;
  },
  bulkCreate(brand: string, model: string, key: string, file: File) {
    const form = new FormData();
    form.append('file', file);
    return requestClient.post<ModelQrBatchCreateResult>(
      `${collection(brand, model)}/bulk`,
      form,
      {
        headers: { 'Content-Type': 'multipart/form-data', 'Idempotency-Key': key },
        timeout: 120_000,
      },
    );
  },
  content(brand: string, model: string, id: string, signal: AbortSignal) {
    return requestClient.get<ModelQrContentDraft>(
      `${entry(brand, model, id)}/content`,
      {
        signal,
      },
    );
  },
  async exportContent(
    brand: string,
    model: string,
    id: string,
    format: ScanContentFormat,
  ) {
    const response = await requestClient.get<{ data: Blob }>(
      `${entry(brand, model, id)}/content/exchange/${format}`,
      { responseReturn: 'raw', responseType: 'blob' },
    );
    return response.data;
  },
  importContent(
    brand: string,
    model: string,
    id: string,
    format: ScanContentFormat,
    file: File,
    signal: AbortSignal,
  ) {
    return requestClient.post<ModelQrImportPreview>(
      `${entry(brand, model, id)}/content/exchange/${format}/preview`,
      file,
      {
        headers: { 'Content-Type': 'application/octet-stream' },
        showErrorMessage: false,
        signal,
      },
    );
  },
  history(
    brand: string,
    model: string,
    id: string,
    page: number,
    signal: AbortSignal,
  ) {
    return requestClient.get<
      CatalogPage<ModelQrRelease> & { active_release_id: null | string }
    >(`${entry(brand, model, id)}/publication-history`, {
      params: { page, page_size: 10 },
      showErrorMessage: false,
      signal,
    });
  },
  releasePreview(
    brand: string,
    model: string,
    id: string,
    release: string,
    signal: AbortSignal,
    locale?: string,
  ) {
    return requestClient.get<{ html: string; locales?: string[]; version: number }>(
      `${entry(brand, model, id)}/publication-history/${release}`,
      { params: { locale }, showErrorMessage: false, signal },
    );
  },
  reviewComparison(
    brand: string,
    model: string,
    id: string,
    signal: AbortSignal,
    locale?: string,
  ) {
    return requestClient.get<ModelQrComparison>(
      `${entry(brand, model, id)}/reviews/comparison`,
      { params: { locale }, showErrorMessage: false, signal },
    );
  },
  retryPublication(brand: string, model: string, id: string, jobId: string) {
    return requestClient.post<{ failed_job_id: string; job_id: string }>(
      `${entry(brand, model, id)}/publication-jobs/${jobId}/retry`,
      undefined,
      { showErrorMessage: false },
    );
  },
  rollback(
    brand: string,
    model: string,
    id: string,
    release: string,
    active: string,
    reason: string,
    key: string,
  ) {
    return requestClient.post<{ job_id: string }>(
      `${entry(brand, model, id)}/publication-history/${release}/rollback`,
      { expected_release_id: active, reason },
      { headers: { 'Idempotency-Key': key }, showErrorMessage: false },
    );
  },
  image(brand: string, model: string, id: string, signal: AbortSignal) {
    return requestClient.get<{
      generation_verification?: ModelQrGenerationVerification | null;
      image_url: string;
    }>(`${entry(brand, model, id)}/image`, { signal });
  },
  download(
    brand: string,
    model: string,
    id: string,
    format: 'png' | 'svg' | 'pdf',
    size: ModelQrOutputSize = '10',
  ) {
    const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
    return `${base}${entry(brand, model, id)}/download/${format}?size=${size}`;
  },
  savedPreview(brand: string, model: string, id: string, signal: AbortSignal, locale?: string) {
    return requestClient.get<{ html: string; locales?: string[] }>(
      `${entry(brand, model, id)}/preview`,
      { params: { locale }, signal },
    );
  },
  save(
    brand: string,
    model: string,
    id: string,
    version: number,
    input: ModelQrContentInput,
  ) {
    return requestClient.put<ModelQrContentDraft>(
      `${entry(brand, model, id)}/content`,
      input,
      { headers: versionHeader(version) },
    );
  },
  preview(
    brand: string,
    model: string,
    id: string,
    input: ModelQrContentInput,
    signal: AbortSignal,
    locale?: string,
  ) {
    return requestClient.post<{ html: string }>(
      `${entry(brand, model, id)}/content/preview`,
      input,
      { params: { locale }, signal },
    );
  },
  publish(brand: string, model: string, qr: ModelQr) {
    return requestClient.post<ModelQr>(
      `${entry(brand, model, qr.id)}/publish`,
      {},
      { headers: versionHeader(qr.version), showErrorMessage: false },
    );
  },
  submit(brand: string, model: string, qr: ModelQr) {
    return requestClient.post<ModelQr>(
      `${entry(brand, model, qr.id)}/reviews`,
      {},
      { headers: versionHeader(qr.version), showErrorMessage: false },
    );
  },
  cancelReview(qr: ModelQr) {
    return requestClient.post<ModelQr>(
      `${entry(qr.brand_id, qr.model_id, qr.id)}/reviews/cancel`,
      { expected_review_id: qr.review_id },
      { headers: versionHeader(qr.version), showErrorMessage: false },
    );
  },
  decide(
    brand: string,
    model: string,
    qr: ModelQr,
    decision: 'approve' | 'return',
    reason: string,
  ) {
    return requestClient.post<ModelQr>(
      `${entry(brand, model, qr.id)}/reviews/decision`,
      {
        decision,
        expected_review_id: qr.review_id,
        ...(reason ? { reason } : {}),
      },
      { headers: versionHeader(qr.version) },
    );
  },
  remove(brand: string, model: string, qr: ModelQr) {
    return requestClient.delete(entry(brand, model, qr.id), {
      headers: versionHeader(qr.version),
      responseReturn: 'raw',
    });
  },
  requestWithdrawal(brand: string, model: string, qr: ModelQr, reason: string) {
    return requestClient.post<ModelQr>(
      `${entry(brand, model, qr.id)}/withdrawal-reviews`,
      { reason },
      { headers: versionHeader(qr.version), showErrorMessage: false },
    );
  },
};
