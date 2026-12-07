import type { CatalogPage, CatalogQuery } from './catalog';

import { requestClient } from '#/api/request';

export type AuditScope = 'business' | 'security';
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
  return requestClient.get<CatalogPage<AuditRecord>>('/audit-events', {
    params,
    signal,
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
