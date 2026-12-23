import type { LoginResult } from './auth';
import type { AssignableRole } from './members';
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
    file_capacity_gb?: number | null;
    registration: boolean;
    registration_role: AssignableRole;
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
    batch_max: number;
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

function cachedFavicon() {
  try {
    return localStorage.getItem('pbdmps-platform-favicon') || '';
  } catch {
    return '';
  }
}

function cacheFavicon(value: string) {
  try {
    if (value) localStorage.setItem('pbdmps-platform-favicon', value);
    else localStorage.removeItem('pbdmps-platform-favicon');
  } catch {
    return;
  }
}

const savedFavicon = cachedFavicon();
if (savedFavicon) platform.value.appearance.favicon = savedFavicon;

export async function loadPlatform() {
  try {
    const info = await authRequestClient.get<Platform>('/auth/platform', {
      showErrorMessage: false,
    });
    if (info?.appearance) {
      platform.value = info;
      cacheFavicon(info.appearance.favicon);
    }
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
export const memberInvitationsEnabled = false;

export function invitationDefaults() {
  return requestClient.get<{ enabled: boolean; invite_hours: number }>(
    '/team/invitations/defaults',
  );
}
export interface InvitationResult {
  id: string;
  url: string;
  delivery: 'none' | 'sent' | 'failed' | 'sending';
  expires_at: string;
}
export interface InvitationRecord extends Omit<InvitationResult, 'url'> {
  url: string | null;
  email: string | null;
  role: AssignableRole;
  issuer: string;
  created_at: string | null;
  status: 'pending' | 'expired' | 'used' | 'revoked' | 'inactive';
  registered_user: string | null;
}
export function inviteStaff(
  role: AssignableRole,
  email?: string,
  expires_at?: string,
) {
  return requestClient.post<InvitationResult>('/team/invitations', {
    role,
    email,
    expires_at,
    hash_router: import.meta.env.VITE_ROUTER_HISTORY === 'hash',
  });
}
export function invitationRecords(page: number) {
  return requestClient.get<{
    items: InvitationRecord[];
    total: number;
  }>('/team/invitations', { params: { page } });
}
export function revokeInvitation(id: string) {
  return requestClient.post(`/team/invitations/${id}/revoke`);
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
