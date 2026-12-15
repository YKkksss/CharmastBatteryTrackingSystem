import { useAppConfig } from '@vben/hooks';
import { i18n } from '@vben/locales';
import { preferences } from '@vben/preferences';
import {
  defaultResponseInterceptor,
  errorMessageResponseInterceptor,
  RequestClient,
} from '@vben/request';

import { message } from 'ant-design-vue';

interface ApiFailure {
  config?: { showErrorMessage?: boolean; signal?: AbortSignal };
  response?: {
    config?: { showErrorMessage?: boolean; signal?: AbortSignal };
    data?: {
      code?: unknown;
      details?: Record<string, unknown>;
      message?: unknown;
    };
    status?: number;
  };
}

const { apiURL } = useAppConfig(import.meta.env, import.meta.env.PROD);
const writeMethods = new Set(['delete', 'patch', 'post', 'put']);

export function getHttpStatus(error: unknown): number | undefined {
  return (error as ApiFailure | null | undefined)?.response?.status;
}

export function getApiErrorCode(error: unknown): string | undefined {
  const code = (error as ApiFailure | null | undefined)?.response?.data?.code;
  return typeof code === 'string' ? code : undefined;
}

export function getApiErrorDetails(
  error: unknown,
): Record<string, unknown> | undefined {
  return (error as ApiFailure | null | undefined)?.response?.data?.details;
}

export function getApiMessage(error: unknown, fallback: string): string {
  const details = (error as ApiFailure | null | undefined)?.response?.data;
  return typeof details?.message === 'string' && details.message
    ? details.message
    : fallback;
}

function createRequestClient() {
  const client = new RequestClient({
    allowAbsoluteUrls: false,
    baseURL: apiURL || '/api/v1',
    responseReturn: 'data',
    withCredentials: true,
  });

  client.addRequestInterceptor({
    async fulfilled(config) {
      config.headers['Accept-Language'] =
        i18n.global.locale.value || preferences.app.locale;
      if (config.method && writeMethods.has(config.method.toLowerCase())) {
        const csrf = await authRequestClient.get<{ csrf_token: string }>(
          '/auth/csrf',
          { showErrorMessage: config.showErrorMessage },
        );
        config.headers['X-CSRF-Token'] = csrf.csrf_token;
      }
      return config;
    },
  });
  client.addResponseInterceptor(
    defaultResponseInterceptor({
      codeField: 'code',
      dataField: 'data',
      successCode: 0,
    }),
  );
  return client;
}

export const authRequestClient = createRequestClient();
export const requestClient = createRequestClient();

requestClient.addResponseInterceptor({
  async rejected(error) {
    const status = getHttpStatus(error);
    const details = (error as ApiFailure | undefined)?.response?.data?.details;
    const changedPermissions =
      status === 403 &&
      (getApiErrorCode(error) === 'PAGE_ACCESS_DENIED' ||
        Array.isArray(details?.missing_pages) ||
        Array.isArray(details?.missing_permissions));
    if (status === 401 || changedPermissions) {
      const { useAuthStore } = await import('#/store');
      const auth = useAuthStore();
      if (status === 401) void auth.expireSession();
      else void auth.refreshAccess();
    }
    throw error;
  },
});
requestClient.addResponseInterceptor(
  errorMessageResponseInterceptor((fallback, error) => {
    const failure = error as ApiFailure | null | undefined;
    const config = failure?.config ?? failure?.response?.config;
    if (!config?.signal?.aborted && config?.showErrorMessage !== false && getHttpStatus(error) !== 401) {
      message.error(getApiMessage(error, fallback));
    }
  }),
);
