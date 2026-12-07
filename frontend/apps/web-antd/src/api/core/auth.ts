import { authRequestClient } from '#/api/request';

export interface LoginParams {
  password: string;
  username: string;
}

export interface StaffUser {
  display_name: string;
  id: string;
  role: 'admin' | 'editor';
  status: 'active';
  username: string;
}

export interface StaffSession {
  capabilities: string[];
  created_at: string;
  current: boolean;
  expires_at: string;
  id: string;
  last_seen_at: string;
  mfa_verified_at: null | string;
  pages?: string[];
  user: StaffUser;
}

interface LoginResult {
  expires_at: string;
  step: 'authenticated';
  user: StaffUser;
}

export function loginApi(data: LoginParams) {
  return authRequestClient.post<LoginResult>('/auth/login', data);
}

export function getSessionApi() {
  return authRequestClient.get<StaffSession>('/auth/session');
}

export async function changePasswordApi(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  await authRequestClient.post(
    '/me/password',
    { current_password: currentPassword, new_password: newPassword },
    { responseReturn: 'raw' },
  );
}

export async function logoutApi(): Promise<void> {
  await authRequestClient.post('/auth/logout', undefined, {
    responseReturn: 'raw',
  });
}
