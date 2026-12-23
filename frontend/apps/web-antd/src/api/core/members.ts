import type { StaffUser } from './auth';

import {
  getApiErrorCode,
  getApiMessage,
  getHttpStatus,
  requestClient,
} from '#/api/request';
import { $t } from '#/locales';

export type MemberRole = StaffUser['role'];
export type AssignableRole = Exclude<MemberRole, 'super_admin'>;
export type MemberStatus = 'active' | 'disabled' | 'invited';

export interface TeamMember extends Omit<StaffUser, 'status'> {
  created_at: string;
  status: MemberStatus;
  updated_at: string;
}

export interface MemberQuery {
  page: number;
  page_size: number;
  q?: string;
  role?: MemberRole;
  status?: MemberStatus;
}

interface MemberPage {
  items: TeamMember[];
  page: number;
  page_size: number;
  total: number;
}

interface CreateMemberInput {
  password: string;
  role: AssignableRole;
  username: string;
}

export interface AssignablePage {
  assignable: boolean;
  code: string;
  label: string;
  required?: boolean;
}

export interface AssignablePermission extends AssignablePage {
  group: string;
}

export interface MemberPermissions {
  available: AssignablePermission[];
  available_pages: AssignablePage[];
  pages: string[];
  permissions: string[];
  version: number;
}

export function listMembers(query: MemberQuery, signal: AbortSignal) {
  return requestClient.get<MemberPage>('/team/users', {
    params: query,
    showErrorMessage: false,
    signal,
  });
}

export function createMember(input: CreateMemberInput) {
  return requestClient.post<TeamMember>('/team/users', input);
}

export function requestAdminTransfer(
  id: string,
  version: number,
  method: 'email' | 'password',
) {
  return requestClient.post<{
    challenge: string;
    public_key?: string;
    resend_after?: number;
  }>(`/team/users/${id}/transfer/request`, { method, version }, {
    showErrorMessage: false,
  });
}

export function confirmAdminTransfer(
  id: string,
  input: { challenge: string; version: number } & (
    | { code: string; method: 'email' }
    | { encrypted_password: string; method: 'password' }
  ),
) {
  return requestClient.post<{ transferred: true }>(
    `/team/users/${id}/transfer`,
    input,
    { showErrorMessage: false },
  );
}

export function readMemberPermissions(id: string, signal?: AbortSignal) {
  return requestClient.get<
    MemberPermissions & Pick<TeamMember, 'role' | 'status'>
  >(`/team/users/${id}/permissions`, {
    showErrorMessage: false,
    signal,
  });
}

export function getMemberDialogError(error: unknown, fallback: string): string {
  const message = getApiMessage(error, '');
  if (getHttpStatus(error) === 404) {
    if (
      getApiErrorCode(error) === 'MEMBER_NOT_FOUND' ||
      message === '没有找到该成员。'
    ) {
      return $t('members.memberNotFound');
    }
    if (!message || message === '资源不存在') {
      return $t('members.managementUnavailable');
    }
  }
  return message || fallback;
}

export function updateMemberPermissions(
  id: string,
  input: Pick<MemberPermissions, 'pages' | 'permissions' | 'version'>,
) {
  return requestClient.put<MemberPermissions>(
    `/team/users/${id}/permissions`,
    input,
    { showErrorMessage: false },
  );
}

export function updateMemberAccess(
  id: string,
  input: { role: AssignableRole; status: 'active' | 'disabled'; version: number },
) {
  return requestClient.request(`/team/users/${id}/access`, {
    data: input,
    method: 'PATCH',
    showErrorMessage: false,
  });
}

export async function resetMemberPassword(id: string, password: string) {
  await requestClient.post(
    `/team/users/${id}/reset-password`,
    { password },
    {
      responseReturn: 'raw',
      showErrorMessage: false,
    },
  );
}
