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
import { staffAuthorities, staffRoles } from '#/router/page-access';
import { safeReturnPath } from '#/router/return-path';
import { routes } from '#/router/routes';

type SessionRestoreResult =
  | { session: StaffSession; status: 'authenticated' }
  | { status: 'anonymous' }
  | { status: 'unavailable' };

export const useAuthStore = defineStore('auth', () => {
  const accessStore = useAccessStore();
  const userStore = useUserStore();
  const router = useRouter();
  const session = shallowRef<null | StaffSession>(null);
  const sessionChecked = ref(false);
  const sessionError = ref('');
  const loginLoading = ref(false);
  const logoutLoading = ref(false);
  let pendingSession: Promise<SessionRestoreResult> | undefined;
  let sessionRevision = 0;

  accessStore.$reset();

  function restoreSession(force = false): Promise<SessionRestoreResult> {
    if (pendingSession) {
      if (!force) {
        return pendingSession;
      }
      const pending = pendingSession;
      return pending
        .catch(() => undefined)
        .then(() => {
          if (pendingSession === pending) {
            pendingSession = undefined;
          }
          if (session.value && sessionChecked.value) {
            return { session: session.value, status: 'authenticated' };
          }
          return restoreSession(true);
        });
    }
    if (
      !force &&
      sessionChecked.value &&
      (!session.value || Date.parse(session.value.expires_at) > Date.now())
    ) {
      return Promise.resolve(
        session.value
          ? { session: session.value, status: 'authenticated' }
          : { status: 'anonymous' },
      );
    }

    const revision = sessionRevision;
    pendingSession = getSessionApi()
      .then<SessionRestoreResult>((result) => {
        if (revision !== sessionRevision) {
          return { status: 'anonymous' };
        }
        const previous = session.value;
        if (
          previous &&
          (previous.id !== result.id ||
            staffAuthorities(previous).join() !==
              staffAuthorities(result).join())
        ) {
          accessStore.setIsAccessChecked(false);
          accessStore.setAccessMenus([]);
        }
        session.value = result;
        sessionChecked.value = true;
        sessionError.value = '';
        userStore.setUserInfo({
          avatar: result.user.avatar || '',
          realName: result.user.display_name,
          roles: staffRoles(result.user.role),
          userId: result.user.id,
          username: result.user.username,
        });
        return { session: result, status: 'authenticated' };
      })
      .catch<SessionRestoreResult>((error: unknown) => {
        if (revision !== sessionRevision) {
          return { status: 'anonymous' };
        }
        if (getHttpStatus(error) !== 401) {
          sessionChecked.value = false;
          sessionError.value = $t('page.auth.sessionUnavailable');
          return { status: 'unavailable' };
        }

        const hadSession = session.value !== null;
        session.value = null;
        sessionChecked.value = true;
        if (hadSession) {
          userStore.$reset();
          accessStore.$reset();
          resetStaticRoutes(router, routes);
        }
        sessionError.value = hadSession
          ? $t('ui.fallback.http.unauthorized')
          : '';
        return { status: 'anonymous' };
      })
      .finally(() => {
        if (revision === sessionRevision) {
          pendingSession = undefined;
        }
      });

    return pendingSession;
  }

  async function refreshAccess() {
    const current = router.currentRoute.value;
    const result = await restoreSession(true);
    if (
      result.status !== 'unavailable' &&
      !accessStore.isAccessChecked &&
      router.currentRoute.value === current &&
      current.path !== LOGIN_PATH
    ) {
      await router.replace({
        force: true,
        hash: current.hash,
        path: current.path,
        query: current.query,
      });
    }
  }

  async function authLogin(params: LoginParams) {
    return authenticate(() => loginApi(params));
  }

  async function authenticate(submit: () => Promise<unknown>) {
    if (loginLoading.value) {
      return;
    }

    loginLoading.value = true;
    sessionError.value = '';
    try {
      await submit();
      sessionRevision += 1;
      pendingSession = undefined;
      session.value = null;
      sessionChecked.value = false;
      const current = await restoreSession(true);
      const next = safeReturnPath(
        router.currentRoute.value.query.redirect,
        preferences.app.defaultHomePath,
      );
      if (current.status === 'authenticated') {
        await router.replace(next);
      } else if (current.status === 'unavailable') {
        await router.replace({
          name: 'SessionUnavailable',
          query: { redirect: next },
          replace: true,
        });
      } else {
        sessionError.value = $t('page.auth.loginFailed');
      }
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
    authenticate,
    clearLocalSession: () => leaveSession(false),
    expireSession,
    loginLoading,
    logout,
    refreshAccess,
    restoreSession,
    session,
    sessionError,
  };
});
