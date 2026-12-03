import type {
  ComponentRecordType,
  GenerateMenuAndRoutesOptions,
} from '@vben/types';

import { generateAccessible } from '@vben/access';

import { BasicLayout, IFrameView } from '#/layouts';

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
    },
  );

  return {
    accessibleMenus: flattenSidebarMenus(accessibleMenus),
    accessibleRoutes,
  };
}

export { generateAccess };
