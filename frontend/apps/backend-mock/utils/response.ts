import type { H3Event } from 'h3';

import { setResponseStatus } from 'h3';

export function useResponseSuccess<T>(data: T) {
  return { code: 0, data, error: null, message: 'ok' };
}

export function useResponseError(message: string) {
  return { code: -1, data: null, error: message, message };
}

export function forbiddenResponse(event: H3Event, message = 'Forbidden') {
  setResponseStatus(event, 403);
  return useResponseError(message);
}

export function unAuthorizedResponse(event: H3Event) {
  setResponseStatus(event, 401);
  return useResponseError('Unauthorized');
}
