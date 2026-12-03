import type { H3Event } from 'h3';

import { deleteCookie, getCookie, setCookie } from 'h3';

const cookieOptions = {
  httpOnly: true,
  path: '/api/auth',
  sameSite: 'lax' as const,
};

export function clearRefreshTokenCookie(event: H3Event) {
  deleteCookie(event, 'jwt', cookieOptions);
}

export function setRefreshTokenCookie(event: H3Event, refreshToken: string) {
  setCookie(event, 'jwt', refreshToken, {
    ...cookieOptions,
    maxAge: 24 * 60 * 60,
  });
}

export function getRefreshTokenFromCookie(event: H3Event) {
  return getCookie(event, 'jwt');
}
