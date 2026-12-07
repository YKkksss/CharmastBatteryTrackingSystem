import type { Router } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';
import { preferences } from '@vben/preferences';
import { getTabKey, useAccessStore, useTabbarStore } from '@vben/stores';
import { startProgress, stopProgress } from '@vben/utils';

import { accessRoutes, coreRouteNames } from '#/router/routes';
import { useAuthStore } from '#/store';

import { generateAccess } from './access';
import {
  NO_PAGE_ACCESS_PATH,
  permitsRoute,
  staffAuthorities,
  staffHomePath,
} from './page-access';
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
    const accessStore = useAccessStore();
    const result = await authStore.restoreSession(
      accessStore.isAccessChecked &&
        authStore.session?.user.role === 'editor' &&
        authStore.session.pages !== undefined,
    );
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
    const authorities = staffAuthorities(session);
    const shouldRegister = !accessStore.isAccessChecked;
    if (shouldRegister) {
      const { accessibleMenus, accessibleRoutes } = await generateAccess({
        roles: authorities,
        router,
        routes: accessRoutes,
      });

      if (authStore.session?.id !== session.id) {
        return { path: LOGIN_PATH, replace: true };
      }

      accessStore.setAccessMenus(accessibleMenus);
      accessStore.setAccessRoutes(accessibleRoutes);
      accessStore.setIsAccessChecked(true);

      const tabbar = useTabbarStore();
      const disabledTabKeys = tabbar.getTabs
        .filter(
          (tab) =>
            !permitsRoute(router.resolve(tab.path).meta.authority, authorities),
        )
        .map((tab) => tab.key ?? getTabKey(tab));
      if (disabledTabKeys.length > 0) {
        disabledTabKeys.forEach((key) => tabbar.removeCachedRoute(key));
        await tabbar._bulkCloseByKeys(disabledTabKeys);
      }
    }

    const home = staffHomePath(accessStore.accessMenus, defaultPath);
    if (
      !permitsRoute(router.resolve(to.fullPath).meta.authority, authorities) ||
      (home === NO_PAGE_ACCESS_PATH && to.path !== home) ||
      (home !== NO_PAGE_ACCESS_PATH && to.path === NO_PAGE_ACCESS_PATH)
    ) {
      return { path: home, replace: true };
    }
    return shouldRegister
      ? { hash: to.hash, path: to.path, query: to.query, replace: true }
      : true;
  });
}

function createRouterGuard(router: Router) {
  setupCommonGuard(router);
  setupAccessGuard(router);
}

export { createRouterGuard };
