import type { MenuRecordRaw } from '@vben/types';

import type { StaffSession } from '#/api/core/auth';

const staffPageCodes = [
  'page.workspace',
  'page.brands',
  'page.models',
  'page.batches',
  'page.reviews',
  'page.links',
  'page.sites',
  'page.files',
  'page.analytics',
  'page.audit',
  'page.tutorial',
];

export const NO_PAGE_ACCESS_PATH = '/manage/no-page-access';

export function staffRoles(role: StaffSession['user']['role']) {
  return role === 'super_admin' ? [role, 'admin'] : [role];
}

export function staffAuthorities(session: StaffSession): string[] {
  return [...staffRoles(session.user.role), ...staffPageCodes];
}

export function permitsRoute(
  required: string[] | undefined,
  authorities: string[],
) {
  return !required || required.some((code) => authorities.includes(code));
}

export function staffHomePath(menus: MenuRecordRaw[], preferredPath: string) {
  if (menus.some((menu) => menu.path === preferredPath)) {
    return preferredPath;
  }
  return menus[0]?.path ?? NO_PAGE_ACCESS_PATH;
}
