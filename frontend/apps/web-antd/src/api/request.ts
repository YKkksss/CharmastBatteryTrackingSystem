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
  response?: {
    data?: { code?: unknown; message?: unknown };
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
    if (getHttpStatus(error) === 401) {
      const { useAuthStore } = await import('#/store');
      void useAuthStore().expireSession();
    }
    throw error;
  },
});
requestClient.addResponseInterceptor(
  errorMessageResponseInterceptor((fallback, error) => {
    if (getHttpStatus(error) !== 401) {
      message.error(getApiMessage(error, fallback));
    }
  }),
);
