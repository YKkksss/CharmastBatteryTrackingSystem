import { requestClient } from '#/api/request';
import { $t } from '#/locales';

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
  revisions?: Record<string, Record<string, string>>;
  source_locale: string;
  source_units: Record<string, string>;
  stale_units?: Record<
    string,
    Record<string, { origin: 'automatic' | 'manual'; text: string }>
  >;
  units: Record<string, Record<string, string>>;
}

export interface ScanTranslationConflict {
  current_revision: null | string;
  current_text: null | string;
  key: string;
}

export function scanTranslationErrorMessage(error: null | string) {
  switch (error) {
    case 'service_error':
    case 'provider_translation_failed':
      return $t('scan-translations.taskError.provider');
    case 'provider_language_code':
      return $t('scan-translations.taskError.language');
    case 'translation_revision_changed':
      return $t('scan-translations.taskError.changed');
    case 'translation_actor_missing':
      return $t('scan-translations.taskError.actorMissing');
    case 'translation_permission_revoked':
      return $t('scan-translations.taskError.permissionRevoked');
    case 'translation_target_unavailable':
      return $t('scan-translations.taskError.targetUnavailable');
    default:
      return error || '—';
  }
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
    body: { locales?: string[]; replace?: boolean; retry?: boolean; source_locale?: string },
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
    expectedRevisions: Record<string, null | string>,
  ) {
    return requestClient.request<ScanTranslations>(path(target), {
      data: {
        expected_revisions: expectedRevisions,
        locale,
        source_units: sourceUnits,
        values,
      },
      method: 'PATCH',
      showErrorMessage: false,
    });
  },
};
