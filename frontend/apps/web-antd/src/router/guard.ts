import type { Router } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';
import { preferences } from '@vben/preferences';
import { useAccessStore } from '@vben/stores';
import { startProgress, stopProgress } from '@vben/utils';

import { accessRoutes, coreRouteNames } from '#/router/routes';
import { useAuthStore } from '#/store';

import { generateAccess } from './access';
import { safeReturnPath } from './return-path';

function setupCommonGuard(router: Router) {
  const loadedPaths = new Set<string>();

  router.beforeEach((to) => {
    to.meta.loaded = loadedPaths.has(to.path);
    if (!to.meta.loaded && preferences.transition.progress) {
      void startProgress();
    }
  });

  router.afterEach((to) => {
    loadedPaths.add(to.path);
    if (preferences.transition.progress) {
      void stopProgress();
    }
  });

  router.onError(() => void stopProgress());
}

function setupAccessGuard(router: Router) {
  router.beforeEach(async (to) => {
    const defaultPath = preferences.app.defaultHomePath;
    const isLogin = to.name === 'Login';
    if (
      !isLogin &&
      (coreRouteNames.includes(to.name) || to.meta.ignoreAccess)
    ) {
      return true;
    }

    const authStore = useAuthStore();
    const result = await authStore.restoreSession();
    const next = safeReturnPath(
      isLogin ? to.query.redirect : to.fullPath,
      defaultPath,
    );
    if (result.status === 'unavailable') {
      return {
        name: 'SessionUnavailable',
        query: { redirect: next },
        replace: true,
      };
    }

    if (isLogin) {
      return result.status === 'authenticated' ? next : true;
    }

    if (result.status === 'anonymous') {
      return {
        path: LOGIN_PATH,
        query: next === defaultPath ? {} : { redirect: next },
        replace: true,
      };
    }

    const { session } = result;
    const accessStore = useAccessStore();
    if (accessStore.isAccessChecked) {
      return true;
    }

    const { accessibleMenus, accessibleRoutes } = await generateAccess({
      roles: [session.user.role],
      router,
      routes: accessRoutes,
    });

    if (authStore.session?.id !== session.id) {
      return { path: LOGIN_PATH, replace: true };
    }

    accessStore.setAccessMenus(accessibleMenus);
    accessStore.setAccessRoutes(accessibleRoutes);
    accessStore.setIsAccessChecked(true);
    return { hash: to.hash, path: to.path, query: to.query, replace: true };
  });
}

function createRouterGuard(router: Router) {
  setupCommonGuard(router);
  setupAccessGuard(router);
}

export { createRouterGuard };
