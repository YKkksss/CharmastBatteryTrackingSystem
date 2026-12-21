import type { CatalogPage, CatalogQuery } from './catalog';

import { requestClient } from '#/api/request';

export type AuditScope = 'business' | 'security';

export interface LoginEvent {
  account: string;
  browser: string;
  device: string;
  id: string;
  ip: null | string;
  method: 'email_code' | 'password';
  occurred_at: string;
  outcome: 'failure' | 'success';
  region: string;
}

export type AuditValue =
  | AuditValue[]
  | boolean
  | null
  | number
  | string
  | { [key: string]: AuditValue };

export interface AuditRecord {
  action: string;
  actor: { id: null | string; kind: string; name: string };
  brand_id: null | string;
  id: string;
  object: { id: string; kind: string };
  occurred_at: string;
  outcome: string;
  review?: {
    activate_on_approval?: boolean;
    batch_code?: string;
    model_name?: string;
    operation?: 'activate' | 'content' | 'delete';
    qr_token?: string;
    revision_number?: number;
    stage: 'approved' | 'cancelled' | 'returned' | 'submitted';
    submitted_name: string;
    template_name?: string;
  };
}

export interface AuditDifference {
  after: { present: boolean; value: AuditValue };
  before: { present: boolean; value: AuditValue };
  path: string[];
}

interface AuditEvent extends AuditRecord {
  correlation_id: string;
  field_changes: AuditDifference[];
  metadata: Record<string, AuditValue>;
  reason: null | string;
}

export function queryAudit(params: CatalogQuery, signal: AbortSignal) {
  return requestClient.get<
    CatalogPage<AuditRecord> & { available_actions: string[] }
  >('/audit-events', { params, signal });
}

export function queryLoginEvents(params: CatalogQuery, signal: AbortSignal) {
  return requestClient.get<CatalogPage<LoginEvent>>('/auth/login-events', {
    headers: { 'Cache-Control': 'no-store' },
    params,
    signal,
    showErrorMessage: false,
  });
}

export function readAudit(
  { id, scope }: { id: string; scope: AuditScope },
  signal: AbortSignal,
) {
  return requestClient.get<AuditEvent>(
    `/audit-events/${encodeURIComponent(id)}`,
    {
      params: scope === 'security' ? { scope } : undefined,
      signal,
    },
  );
}
