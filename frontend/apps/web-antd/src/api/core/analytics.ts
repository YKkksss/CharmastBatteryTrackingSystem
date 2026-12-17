import { requestClient } from '#/api/request';

export const dimensions = [
  'day',
  'brand',
  'model',
  'batch',
  'qr',
  'region',
  'language',
  'browser',
  'device',
  'source',
] as const;
export type Dimension = (typeof dimensions)[number];
export type OptionKind = Exclude<Dimension, 'brand' | 'day' | 'source'>;
export type Coverage = 'complete' | 'not_collected' | 'partial';
export type EntrySource = 'direct' | 'qr' | 'unknown';
export type CoverageReason =
  | 'before_enablement'
  | 'disabled'
  | 'enabled_during_day'
  | 'interrupted'
  | 'outside_retention'
  | 'pending';

export interface VisitFilters {
  batch_id?: string;
  brand_id?: string;
  browser?: string;
  device?: string;
  from_date: string;
  group_by: Dimension;
  language?: string;
  model_id?: string;
  qr_key?: string;
  region?: string;
  source?: EntrySource;
  to_date: string;
}

export interface VisitMetric {
  coverage: Coverage;
  pv: null | number;
  uv: null | number;
  uv_available: boolean;
}

export interface VisitItem extends VisitMetric {
  key: null | string;
  label: null | string;
  reason?: CoverageReason | null;
}

export interface VisitReport {
  as_of: string;
  coverage: Coverage;
  enabled_at: null | string;
  items: VisitItem[];
  processed_through_at: null | string;
  retention_start: null | string;
  timezone: string;
  total: number;
  totals: VisitMetric;
  trend: VisitItem[];
}

export interface VisitDetail {
  brand: string;
  browser: string;
  device: string;
  id: string;
  ip: string;
  language: string;
  region: string;
  source: Exclude<EntrySource, 'unknown'>;
  url: string;
  visited_at: string;
}

export interface VisitDetails {
  items: VisitDetail[];
  page: number;
  page_size: number;
  started_at: null | string;
  total: number;
}

export interface VisitSettings {
  can_edit: boolean;
  collecting: boolean;
  coverage_start: null | string;
  enabled: boolean;
  enabled_at: null | string;
  geo_ready: boolean;
  processed_through_at: null | string;
  ready: boolean;
  retention_days: number;
}

export const analyticsApi = {
  details(
    params: VisitFilters & { page: number; page_size: number },
    signal: AbortSignal,
  ) {
    return requestClient.get<VisitDetails>('/analytics/visit-details', {
      params,
      signal,
      showErrorMessage: false,
    });
  },
  async export(filters: VisitFilters, format: 'csv' | 'xlsx') {
    const result = await requestClient.post<{ data: Blob }>(
      '/analytics/exports',
      {
        ...filters,
        format,
      },
      { responseReturn: 'raw', responseType: 'blob', showErrorMessage: false },
    );
    return result.data;
  },
  options(
    params: Pick<
      VisitFilters,
      'brand_id' | 'from_date' | 'model_id' | 'to_date'
    > & { kind: OptionKind; q: string },
    signal: AbortSignal,
  ) {
    return requestClient.get<{ label: string; value: string }[]>(
      '/analytics/options',
      { params, signal, showErrorMessage: false },
    );
  },
  report(
    params: VisitFilters & { page: number; page_size: number },
    signal: AbortSignal,
  ) {
    return requestClient.get<VisitReport>('/analytics/visits', {
      params,
      signal,
      showErrorMessage: false,
    });
  },
  settings(signal: AbortSignal) {
    return requestClient.get<VisitSettings>('/analytics/settings', {
      signal,
      showErrorMessage: false,
    });
  },
  updateCollection(enabled: boolean) {
    return requestClient.request<VisitSettings>('/analytics/settings', {
      method: 'PATCH',
      data: { enabled },
      showErrorMessage: false,
    });
  },
  updateRetention(retention_days: number) {
    return requestClient.request<VisitSettings>('/analytics/settings', {
      method: 'PATCH',
      data: { retention_days },
      showErrorMessage: false,
    });
  },
};
