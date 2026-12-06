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

export function listMembers(query: MemberQuery, signal: AbortSignal) {
  return requestClient.get<MemberPage>('/team/users', {
    params: query,
    signal,
  });
}

export function createMember(input: CreateMemberInput) {
  return requestClient.post<TeamMember>('/team/users', input);
}
