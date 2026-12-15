import type { LoginResult } from './auth';
import { ref } from 'vue';
import { authRequestClient, requestClient } from '#/api/request';

export const defaults = {
  name: '乌托邦电池追踪系统',
  title: '',
  copyright: '',
  logo: '',
  favicon: '',
  login_logo: '',
  background: '',
};
export interface Platform {
  appearance: typeof defaults;
  registration: boolean;
  password_length: number;
}
export interface Settings {
  version: number;
  appearance: typeof defaults;
  policy: {
    registration: boolean;
    until: string | null;
    domains: string[];
    invitations: boolean;
    invite_hours: number;
    session_days: number;
    concurrent: boolean;
    password_length: number;
    attempts: number;
  };
  updated_at: string;
  status: {
    users: number;
    sessions: number;
    jobs: number;
    failed: number;
    used: number;
    migration: string;
    pending: number;
    capacity: number;
    file_max: number;
    retention: number;
    sender: null | string;
    template: number;
    region: null | string;
    bucket: string | null;
    cos_region: string | null;
    email_login: boolean;
  };
}
export const platform = ref<Platform>({
  appearance: { ...defaults },
  registration: false,
  password_length: 12,
});
export async function loadPlatform() {
  try {
    const info = await authRequestClient.get<Platform>('/auth/platform', {
      showErrorMessage: false,
    });
    if (info?.appearance) platform.value = info;
  } catch {
    platform.value.registration = false;
  }
}
export function checkService(service: string) {
  return requestClient.post<{ result: string }>('/system/check/' + service);
}

export function getSettings() {
  return requestClient.get<Settings>('/system/settings', {
    showErrorMessage: false,
  });
}
export function saveSettings(
  { version, appearance, policy }: Settings,
  password?: string,
) {
  return requestClient.put<Settings>(
    '/system/settings',
    { version, appearance, policy, password },
    { showErrorMessage: false },
  );
}
export function inviteStaff(email: string) {
  return requestClient.post<{ token: string; expires_at: string }>(
    '/team/invitations',
    { email },
  );
}
export function registerCode(
  email: string,
  question: string,
  answer: number,
  invitation?: string,
) {
  return authRequestClient.post<{
    challenge: string;
    public_key: string;
    expires_at: string;
    resend_after: number;
  }>(
    '/auth/register/request',
    { email, question, answer, invitation },
    { showErrorMessage: false },
  );
}
export function register(data: {
  username: string;
  email: string;
  encrypted_password: string;
  challenge: string;
  code: string;
}) {
  return authRequestClient.post<LoginResult>('/auth/register', data, {
    showErrorMessage: false,
  });
}
