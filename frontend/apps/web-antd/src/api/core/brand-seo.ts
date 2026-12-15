import { requestClient } from '#/api/request';

export const verificationStatuses = ['not_started', 'pending', 'verified'] as const;
type VerificationStatus = (typeof verificationStatuses)[number];

export interface SearchConsoleVerification {
  verification_host: null | string;
  verification_note: null | string;
  verification_status: VerificationStatus;
}

export interface BrandSeo extends SearchConsoleVerification {
  batch_noindex: boolean;
  brand_id: string;
  brand_status: 'active' | 'archived';
  search_console_guide_url: string;
  support_enabled: boolean;
  support_indexable: boolean;
  updated_at: null | string;
  verified_hosts: string[];
  version: number;
}

function settingsPath(brand: string) {
  return `/brands/${encodeURIComponent(brand)}/seo-settings`;
}

export const brandSeoApi = {
  read(brand: string, signal: AbortSignal) {
    return requestClient.get<BrandSeo>(settingsPath(brand), { signal });
  },
  update(settings: BrandSeo, data: SearchConsoleVerification) {
    return requestClient.request<BrandSeo>(settingsPath(settings.brand_id), {
      data,
      headers: { 'If-Match': `"${settings.version}"` },
      method: 'PATCH',
    });
  },
};
