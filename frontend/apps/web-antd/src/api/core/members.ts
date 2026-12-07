import type { StaffUser } from './auth';

import { requestClient } from '#/api/request';

export type MemberRole = StaffUser['role'];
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
  role: MemberRole;
  username: string;
}

export interface AssignablePermission {
  code: string;
  group: string;
  label: string;
}

export interface MemberPermissions {
  available: AssignablePermission[];
  permissions: string[];
  version: number;
}

export function listMembers(query: MemberQuery, signal: AbortSignal) {
  return requestClient.get<MemberPage>('/team/users', {
    params: query,
    signal,
  });
}

export function createMember(input: CreateMemberInput) {
  return requestClient.post<TeamMember>('/team/users', input);
}

export function readMemberPermissions(id: string, signal?: AbortSignal) {
  return requestClient.get<
    MemberPermissions & Pick<TeamMember, 'role' | 'status'>
  >(`/team/users/${id}/permissions`, {
    signal,
  });
}

export function updateMemberPermissions(
  id: string,
  input: Pick<MemberPermissions, 'permissions' | 'version'>,
) {
  return requestClient.put<MemberPermissions>(
    `/team/users/${id}/permissions`,
    input,
  );
}

export function updateMemberAccess(
  id: string,
  input: { role: MemberRole; status: 'active' | 'disabled'; version: number },
) {
  return requestClient.request(`/team/users/${id}/access`, {
    data: input,
    method: 'PATCH',
  });
}

export async function resetMemberPassword(id: string, password: string) {
  await requestClient.post(
    `/team/users/${id}/reset-password`,
    { password },
    {
      responseReturn: 'raw',
    },
  );
}
