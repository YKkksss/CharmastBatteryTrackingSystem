import { authRequestClient, requestClient } from '#/api/request';

export interface LoginQuestion {
  question: string;
  left: number;
  right: number;
  operator: '+' | '×';
  public_key?: string;
}

export type LoginParams =
  | {
      username: string;
      encrypted_password: string;
      question: string;
      answer: number;
    }
  | { email: string; challenge: string; code: string };

export function getLoginQuestion(purpose: 'password' | 'email' | 'register' | 'reset') {
  return authRequestClient.post<LoginQuestion>('/auth/question', { purpose });
}

export function sendLoginEmail(
  email: string,
  question: string,
  answer: number,
) {
  return authRequestClient.post<{
    challenge: string;
    expires_at: string;
    resend_after: number;
  }>('/auth/email-login/request', { email, question, answer });
}

interface ResetChallenge {
  challenge: string;
  expires_at: string;
  public_key: string;
  resend_after: number;
}

interface ResetCredentials {
  challenge: string;
  code: string;
  email: string;
  encrypted_password: string;
}

export function sendResetEmail(email: string, question: string, answer: number) {
  return authRequestClient.post<ResetChallenge>('/auth/password-reset/request', { email, question, answer });
}

export function resetPassword(data: ResetCredentials) {
  return authRequestClient.post<{ reset: boolean }>('/auth/password-reset', data);
}

export function sendPersonalResetEmail(email: string) {
  return requestClient.post<ResetChallenge>('/me/password-reset/request', { email }, { showErrorMessage: false });
}

export function resetPersonalPassword(data: ResetCredentials) {
  return requestClient.post<{ reset: boolean }>('/me/password-reset', data, { showErrorMessage: false });
}

export interface StaffUser {
  avatar?: null | string;
  display_name: string;
  id: string;
  role: 'admin' | 'editor' | 'super_admin';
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

export interface LoginResult {
  expires_at: string;
  step: 'authenticated';
  user: StaffUser;
}

export function loginApi(data: LoginParams) {
  return authRequestClient.post<LoginResult>(
    'code' in data ? '/auth/email-login/verify' : '/auth/login',
    data,
  );
}

export function getSessionApi() {
  return authRequestClient.get<StaffSession>('/auth/session');
}

export interface PersonalProfile extends StaffUser {
  created_at: string;
  email: null | string;
  sessions: Pick<
    StaffSession,
    'created_at' | 'current' | 'expires_at' | 'id' | 'last_seen_at'
  >[];
}

export function getPersonalProfile(signal: AbortSignal) {
  return requestClient.get<PersonalProfile>('/me/profile', {
    signal,
    showErrorMessage: false,
  });
}

export function revokePersonalSession(id: string) {
  return requestClient.delete(`/me/sessions/${encodeURIComponent(id)}`);
}

export async function updateAvatar(file?: File) {
  return file
    ? requestClient.put('/me/avatar', await file.arrayBuffer(), {
        headers: { 'Content-Type': file.type },
      })
    : requestClient.delete('/me/avatar');
}

export function requestEmailBinding(email: string, password?: string) {
  return requestClient.post<{ challenge: string; resend_after: number }>(
    '/me/email/request',
    { email, current_password: password },
    { showErrorMessage: false },
  );
}

export function verifyEmailBinding(
  email: string,
  challenge: string,
  code: string,
) {
  return requestClient.post(
    '/me/email/verify',
    { email, challenge, code },
    { showErrorMessage: false },
  );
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
