import { requestClient } from '#/api/request';

export const managementRequestTypes = [
  'brand_create',
  'brand_update',
  'domain_change',
  'security_change',
  'member_change',
  'brand_delete',
  'formal_delete',
] as const;

export const managementRequestStates = [
  'pending',
  'approved',
  'applied',
  'rejected',
  'conflict',
  'withdrawn',
] as const;

export type ManagementRequestType = (typeof managementRequestTypes)[number];
export type ManagementRequestState = (typeof managementRequestStates)[number];
export type ManagementDecision = 'approve' | 'reject' | 'apply' | 'withdraw';

export type ManagementSubmission =
  | {
      brand: { code: string; description?: string; internal_name: string };
      reason: string;
      request_type: 'brand_create';
    }
  | {
      brand_id: string;
      target_version?: number;
      changes: { description?: null | string; internal_name?: string };
      reason: string;
      request_type: 'brand_update';
    }
  | { brand_id: string; target_version?: number; reason: string; request_type: 'brand_delete' }
  | {
      brand_id?: string;
      target_kind?: 'domain_create' | 'domain_update' | 'model' | 'batch' | 'file' | 'file_version';
      target_id?: string;
      target_version?: number;
      binding?: Record<string, string | boolean>;
      current_description?: string;
      proposed_description: string;
      reason: string;
      request_type: Exclude<
        ManagementRequestType,
        'brand_create' | 'brand_delete' | 'brand_update'
      >;
      target_label: string;
    };

export interface ManagementRequest {
  applicant_id: string;
  applicant_name: string;
  brand_id: null | string;
  brand_name: null | string;
  target_kind: string | null;
  target_id: string | null;
  withdrawn_at: string | null;
  latest_values: Record<string, null | string> | null;
  current_values: Record<string, null | string>;
  decision_note: null | string;
  id: string;
  implementer_name: null | string;
  implemented_at: null | string;
  implementation_note: null | string;
  proposed_values: Record<string, null | string>;
  reason: string;
  request_type: ManagementRequestType;
  result_brand_id: null | string;
  reviewed_at: null | string;
  reviewer_name: null | string;
  state: ManagementRequestState;
  submitted_at: string;
  target_label: string;
  target_version: null | number;
  version: number;
}

export interface ManagementRequestFilters {
  mine?: boolean;
  brand_id?: string;
  page: number;
  page_size: number;
  request_type?: ManagementRequestType;
  state?: ManagementRequestState;
}

interface ManagementRequestPage {
  enabled_types: ManagementRequestType[];
  items: ManagementRequest[];
  total: number;
}

const base = '/admin-change-requests';

export const managementRequestsApi = {
  active(signal: AbortSignal, brand_id?: string) {
    return requestClient.get<(Pick<ManagementRequest, 'brand_id' | 'request_type' | 'target_kind' | 'target_id'> & { id: null | string })[]>(base + '/active', { params: { brand_id }, signal });
  },
  create(input: ManagementSubmission, key: string) {
    return requestClient.post<ManagementRequest>(base, input, {
      headers: { 'Idempotency-Key': key },
    });
  },
  list(params: ManagementRequestFilters, signal: AbortSignal) {
    return requestClient.get<ManagementRequestPage>(base, { params, signal });
  },
  process(
    target: ManagementRequest,
    decision: ManagementDecision,
    note: string,
  ) {
    const suffix = decision === 'apply' || decision === 'withdraw' ? decision : 'decision';
    const body =
      decision === 'withdraw' ? undefined : decision === 'apply' ? { note } : { decision, note: note || null };
    return requestClient.post<ManagementRequest>(
      base + '/' + target.id + '/' + suffix,
      body,
      {
        headers: { 'If-Match': '"' + target.version + '"' },
      },
    );
  },
  read(id: string, signal: AbortSignal) {
    return requestClient.get<ManagementRequest>(base + '/' + id, { signal });
  },
};
