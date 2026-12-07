import type {
  ComponentRecordType,
  GenerateMenuAndRoutesOptions,
} from '@vben/types';

import { generateAccessible } from '@vben/access';

import { BasicLayout, IFrameView } from '#/layouts';

import { permitsRoute } from './page-access';
import { flattenSidebarMenus } from './sidebar-menu';

const forbiddenComponent = () => import('#/views/_core/fallback/forbidden.vue');

async function generateAccess(options: GenerateMenuAndRoutesOptions) {
  const pageMap: ComponentRecordType = import.meta.glob('../views/**/*.vue');

  const layoutMap: ComponentRecordType = {
    BasicLayout,
    IFrameView,
  };

  const { accessibleMenus, accessibleRoutes } = await generateAccessible(
    'frontend',
    {
      ...options,
      forbiddenComponent,
      layoutMap,
      pageMap,
      routes: options.routes.map((route) =>
        permitsRoute(route.meta?.authority, options.roles ?? [])
          ? route
          : {
              alias: route.alias ?? [],
              component: forbiddenComponent,
              meta: {
                ...route.meta,
                affixTab: false,
                hideInBreadcrumb: true,
                hideInMenu: true,
                hideInTab: true,
                keepAlive: false,
                menuVisibleWithForbidden: true,
                title: route.meta?.title ?? 'ui.fallback.forbidden',
              },
              name: route.name,
              path: route.path,
              sensitive: route.sensitive,
              strict: route.strict,
            },
      ),
    },
  );

  return {
    accessibleMenus: flattenSidebarMenus(accessibleMenus),
    accessibleRoutes,
  };
}

export { generateAccess };
