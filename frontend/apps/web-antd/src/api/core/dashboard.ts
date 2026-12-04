import { requestClient } from '#/api/request';

export interface DashboardBrand {
  code: string;
  effective: number;
  failed: number;
  id: string;
  internal_name: string;
  publishing: number;
}

export function getDashboardSummary(signal: AbortSignal) {
  return requestClient.get<{ brands: DashboardBrand[] }>('/dashboard/summary', {
    signal,
  });
}
