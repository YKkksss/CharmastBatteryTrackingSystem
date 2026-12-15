import { requestClient } from '#/api/request';

export const sitePlatforms = ['shopify', 'wordpress', 'custom'] as const;
export const bindingStatuses = [
  'unbound',
  'pending',
  'checking',
  'failed',
  'verified',
  'historical',
  'retired',
] as const;

export type SitePlatform = (typeof sitePlatforms)[number];
export type BindingStatus = (typeof bindingStatuses)[number];
type CheckStatus = 'failed' | 'not_checked' | 'passed';

export interface SiteBinding {
  active_for_new_routes: boolean;
  binding_status: BindingStatus;
  brand_code: string;
  brand_id: string;
  brand_name: string;
  brand_status: 'active' | 'archived';
  has_existing_routes: boolean;
  host: null | string;
  id: null | string;
  last_checked_at: null | string;
  last_error: null | string;
  official_site_url: null | string;
  platform: null | SitePlatform;
  state: null | 'failed' | 'pending' | 'retired' | 'verified';
  tls_current: boolean | null;
  tls_expires_at: null | string;
  verification_job_error: null | string;
  verification_result: null | SiteCheckResult;
  version: number;
}

export interface SiteCheckResult {
  checked_at?: string;
  dns?: CheckStatus;
  endpoints?: {
    address: string;
    error?: string;
    expires_at?: string;
    http_status?: number;
    identity: CheckStatus;
    tls: CheckStatus;
  }[];
  error?: string;
  expires_at?: string;
  identity?: CheckStatus;
  tls?: CheckStatus;
}

export interface SiteDetail extends SiteBinding {
  history: {
    created_at: string;
    finished_at: null | string;
    id: string;
    last_error: null | string;
    result: null | SiteCheckResult;
    state: 'failed' | 'queued' | 'running' | 'succeeded';
  }[];
  host: string;
  id: string;
}

interface SiteBindingPage {
  items: SiteBinding[];
  page: number;
  page_size: number;
  total: number;
}

interface SiteInput {
  official_site_url: string;
  platform: SitePlatform;
}

interface SiteFilters {
  brand_id?: string;
  host?: string;
  page: number;
  page_size: number;
  platform?: SitePlatform;
  state?: BindingStatus;
}

function domainPath(site: SiteDetail) {
  return '/brands/' + site.brand_id + '/domains/' + site.id;
}

function versionHeaders(version: number) {
  return { 'If-Match': '"' + version + '"' };
}

export const sitesApi = {
  create(brand: string, values: SiteInput & { host: string }, key: string) {
    return requestClient.post<SiteBinding>('/brands/' + brand + '/domains', values, {
      headers: { 'Idempotency-Key': key },
    });
  },
  list(params: SiteFilters, signal: AbortSignal) {
    return requestClient.get<SiteBindingPage>('/brand-domains', {
      params,
      signal,
    });
  },
  read(id: string, signal: AbortSignal) {
    return requestClient.get<SiteDetail>('/brand-domains/' + encodeURIComponent(id), { signal });
  },
  update(site: SiteDetail, values: Partial<SiteInput & { active_for_new_routes: boolean }>) {
    return requestClient.request<SiteBinding>(domainPath(site), {
      data: values,
      headers: versionHeaders(site.version),
      method: 'PATCH',
    });
  },
  verify(site: SiteDetail, key: string) {
    return requestClient.post<{ job_id: string }>(domainPath(site) + '/verify', undefined, {
      headers: { ...versionHeaders(site.version), 'Idempotency-Key': key },
    });
  },
};
