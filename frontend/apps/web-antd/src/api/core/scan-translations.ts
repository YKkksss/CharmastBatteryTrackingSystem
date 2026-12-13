import { requestClient } from '#/api/request';

export type ScanTranslationTarget =
  | { brandId: string; modelId: string; qrId: string }
  | { brandId: string; templateId: string };

export type ScanLanguageStatus =
  | 'failed'
  | 'missing'
  | 'partial'
  | 'queued'
  | 'ready'
  | 'running'
  | 'source'
  | 'stale';

export interface ScanLanguageProgress {
  done: number;
  error: null | string;
  locale: string;
  stale?: number;
  status: ScanLanguageStatus;
  total: number;
}

export interface ScanTranslations {
  languages: ScanLanguageProgress[];
  origins?: Record<string, Record<string, 'automatic' | 'manual' | 'source'>>;
  source_locale: string;
  source_units: Record<string, string>;
  stale_units?: Record<
    string,
    Record<string, { origin: 'automatic' | 'manual'; text: string }>
  >;
  units: Record<string, Record<string, string>>;
}

function path(target: ScanTranslationTarget) {
  const brand = `/brands/${encodeURIComponent(target.brandId)}`;
  return 'qrId' in target
    ? `${brand}/models/${encodeURIComponent(target.modelId)}/qr-codes/${encodeURIComponent(target.qrId)}/translations`
    : `${brand}/scan-template/templates/${encodeURIComponent(target.templateId)}/translations`;
}

export const scanTranslationApi = {
  get(target: ScanTranslationTarget, signal: AbortSignal) {
    return requestClient.get<ScanTranslations>(path(target), {
      showErrorMessage: false,
      signal,
    });
  },
  generate(
    target: ScanTranslationTarget,
    body: { locales?: string[]; retry?: boolean; source_locale?: string },
  ) {
    return requestClient.post<ScanTranslations>(path(target), body, {
      showErrorMessage: false,
    });
  },
  save(
    target: ScanTranslationTarget,
    locale: string,
    values: Record<string, string>,
    sourceUnits: Record<string, string>,
  ) {
    return requestClient.request<ScanTranslations>(path(target), {
      data: { locale, source_units: sourceUnits, values },
      method: 'PATCH',
      showErrorMessage: false,
    });
  },
};
