import type { BindingStatus, SiteBinding, SitePlatform } from '#/api/core/sites';

import { sitePlatforms } from '#/api/core/sites';
import { $t } from '#/locales';

export const bindingColors: Partial<Record<BindingStatus, string>> = {
  checking: 'processing',
  failed: 'error',
  pending: 'warning',
  verified: 'success',
};

export function platformLabel(platform: null | SitePlatform) {
  return platform ? $t('sites.platforms.' + platform) : $t('sites.notSet');
}

export function platformOptions() {
  return sitePlatforms.map((value) => ({ label: platformLabel(value), value }));
}

export function tlsStatus(site: SiteBinding) {
  const check = site.verification_result;
  if (check?.tls === 'failed') {
    return check.error === 'CERTIFICATE_EXPIRED' ? 'expired' : 'failed';
  }
  if (check?.tls === 'not_checked' && check?.dns === 'failed') return 'not_checked';
  if (!site.tls_expires_at) return 'not_checked';
  return site.tls_current ? 'passed' : 'expired';
}

export function reasonText(error?: null | string) {
  const errors = [
    'AUTHORIZATION_CHANGED',
    'BINDING_CHANGED',
    'BRAND_MISMATCH',
    'CERTIFICATE_EXPIRED',
    'CERTIFICATE_HOST_MISMATCH',
    'CERTIFICATE_NOT_YET_VALID',
    'CERTIFICATE_UNTRUSTED',
    'DNS_RESOLUTION_FAILED',
    'DNS_TARGET_MISMATCH',
    'HTTPS_TIMEOUT',
    'HTTPS_UNREACHABLE',
    'IDENTITY_STATUS',
    'TARGET_NOT_CONFIGURED',
    'TLS_HANDSHAKE_FAILED',
  ];
  return error && errors.includes(error)
    ? $t('sites.errors.' + error)
    : $t('sites.errors.other');
}
