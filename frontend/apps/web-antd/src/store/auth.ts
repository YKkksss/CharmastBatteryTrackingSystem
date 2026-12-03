import type { LoginParams, StaffSession } from '#/api/core/auth';

import { ref, shallowRef } from 'vue';
import { useRouter } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';
import { preferences } from '@vben/preferences';
import { resetAllStores, useAccessStore, useUserStore } from '@vben/stores';
import { resetStaticRoutes } from '@vben/utils';

import { notification } from 'ant-design-vue';
import { defineStore } from 'pinia';

import { getSessionApi, loginApi, logoutApi } from '#/api/core/auth';
import { getApiMessage, getHttpStatus } from '#/api/request';
import { $t } from '#/locales';
import { safeReturnPath } from '#/router/return-path';
import { routes } from '#/router/routes';

export const useAuthStore = defineStore('auth', () => {
  const accessStore = useAccessStore();
  const userStore = useUserStore();
  const router = useRouter();
  const session = shallowRef<null | StaffSession>(null);
  const sessionChecked = ref(false);
  const sessionError = ref('');
  const loginLoading = ref(false);
  const logoutLoading = ref(false);
  let pendingSession: Promise<null | StaffSession> | undefined;
  let sessionRevision = 0;

  accessStore.$reset();

  function restoreSession(force = false): Promise<null | StaffSession> {
    if (pendingSession) {
      return pendingSession;
    }
    if (
      !force &&
      sessionChecked.value &&
      (!session.value || Date.parse(session.value.expires_at) > Date.now())
    ) {
      return Promise.resolve(session.value);
    }

    const revision = sessionRevision;
    pendingSession = getSessionApi()
      .then((result) => {
        if (revision !== sessionRevision) {
          return null;
        }
        session.value = result;
        sessionError.value = '';
        userStore.setUserInfo({
          avatar: '',
          realName: result.user.display_name,
          roles: [result.user.role],
          userId: result.user.id,
          username: result.user.username,
        });
        return result;
      })
      .catch((error: unknown) => {
        if (revision === sessionRevision) {
          const hadSession = session.value !== null;
          session.value = null;
          if (hadSession) {
            userStore.$reset();
            accessStore.$reset();
            resetStaticRoutes(router, routes);
          }
          sessionError.value = '';
          if (getHttpStatus(error) !== 401) {
            sessionError.value = $t('page.auth.sessionUnavailable');
          } else if (hadSession) {
            sessionError.value = $t('ui.fallback.http.unauthorized');
          }
        }
        return null;
      })
      .finally(() => {
        if (revision === sessionRevision) {
          pendingSession = undefined;
          sessionChecked.value = true;
        }
      });

    return pendingSession;
  }

  async function authLogin(params: LoginParams) {
    if (loginLoading.value) {
      return;
    }

    loginLoading.value = true;
    sessionError.value = '';
    try {
      await loginApi(params);
      const current = await restoreSession(true);
      if (!current) {
        sessionError.value = $t('page.auth.sessionUnavailable');
        return;
      }
      const next = safeReturnPath(
        router.currentRoute.value.query.redirect,
        preferences.app.defaultHomePath,
      );
      await router.replace(next);
    } catch (error) {
      sessionError.value = getApiMessage(error, $t('page.auth.loginFailed'));
    } finally {
      loginLoading.value = false;
    }
  }

  async function leaveSession(expired: boolean) {
    const current = router.currentRoute.value;
    resetAllStores();
    resetStaticRoutes(router, routes);
    sessionChecked.value = true;
    if (expired) {
      sessionError.value = $t('ui.fallback.http.unauthorized');
    }

    if (current.path !== LOGIN_PATH) {
      const home = preferences.app.defaultHomePath;
      const next = safeReturnPath(current.fullPath, home);
      await router.replace({
        path: LOGIN_PATH,
        query: expired && next !== home ? { redirect: next } : {},
      });
    }
  }

  async function expireSession() {
    if (session.value) {
      await leaveSession(true);
    }
  }

  async function logout() {
    if (logoutLoading.value) {
      return;
    }

    logoutLoading.value = true;
    try {
      await logoutApi();
      await leaveSession(false);
    } catch (error) {
      notification.error({
        description: getApiMessage(error, $t('page.auth.logoutFailed')),
        message: $t('common.logout'),
      });
    } finally {
      logoutLoading.value = false;
    }
  }

  function $reset() {
    sessionRevision += 1;
    pendingSession = undefined;
    session.value = null;
    sessionChecked.value = false;
    sessionError.value = '';
    loginLoading.value = false;
    logoutLoading.value = false;
  }

  return {
    $reset,
    authLogin,
    expireSession,
    loginLoading,
    logout,
    restoreSession,
    session,
    sessionError,
  };
});
