import type { CatalogPage, CatalogQuery } from './catalog';

import { requestClient } from '#/api/request';

export interface AuditRecord {
  action: string;
  actor: { id: null | string; kind: string; name: string };
  brand_id: string;
  id: string;
  object: { id: string; kind: string };
  occurred_at: string;
  outcome: string;
}

interface AuditEvent extends AuditRecord {
  correlation_id: string;
  reason: null | string;
}

export function queryAudit(params: CatalogQuery, signal: AbortSignal) {
  return requestClient.get<CatalogPage<AuditRecord>>('/audit-events', {
    params,
    signal,
  });
}

export function readAudit(id: string, signal: AbortSignal) {
  return requestClient.get<AuditEvent>(
    `/audit-events/${encodeURIComponent(id)}`,
    {
      signal,
    },
  );
}
