import type { StaffSession } from '#/api/core/auth';

import { createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { updatePreferences } from '@vben/preferences';
import { initStores, useAccessStore, useTabbarStore } from '@vben/stores';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { getSessionApi, logoutApi } from '#/api/core/auth';
import { routes } from '#/router/routes';
import { useAuthStore } from '#/store';

import { createRouterGuard } from './guard';
import { NO_PAGE_ACCESS_PATH } from './page-access';

vi.mock('#/api/core/auth', () => ({
  getSessionApi: vi.fn(),
  logoutApi: vi.fn(),
}));

vi.mock('#/layouts', () => ({ BasicLayout: {}, IFrameView: {} }));

vi.mock('#/locales', () => ({ $t: (key: string) => key }));

vi.mock('#/router/routes', async (importOriginal) => {
  const original = await importOriginal<typeof import('#/router/routes')>();
  const component = { render: () => null };
  return {
    ...original,
    accessRoutes: original.accessRoutes.map((route) =>
      route.component ? { ...route, component } : route,
    ),
    routes: original.routes.map((route) => ({
      ...route,
      children: route.children?.map((child) => ({ ...child, component })),
      component,
    })),
  };
});

const workspace = '/dashboard/workspace';
const tutorial = '/manage/help';
const getSession = vi.mocked(getSessionApi);

function staffSession(
  pages?: string[],
  role: StaffSession['user']['role'] = 'editor',
): StaffSession {
  const timestamp = new Date().toISOString();
  return {
    capabilities: pages ?? [],
    created_at: timestamp,
    current: true,
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    id: 'test-session',
    last_seen_at: timestamp,
    mfa_verified_at: null,
    pages,
    user: {
      display_name: '测试账号',
      id: 'test-user',
      role,
      status: 'active',
      username: 'test-user',
    },
  };
}

async function setup() {
  const app = createApp({ render: () => null });
  const router = createRouter({
    history: createMemoryHistory(),
    routes: routes.map((route) =>
      route.children ? { ...route, children: route.children.slice() } : route,
    ),
  });
  await initStores(app, { namespace: 'staff-page-permissions-tests' });
  app.use(router);
  const auth = app.runWithContext(useAuthStore);
  const access = app.runWithContext(useAccessStore);
  const tabbar = app.runWithContext(useTabbarStore);
  createRouterGuard(router);
  return { access, auth, router, tabbar };
}

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  updatePreferences({
    app: { defaultHomePath: workspace },
    transition: { progress: false },
  });
});

describe('工作台页面权限', () => {
  it('收起未授权菜单并拦截子页面、旧链接及仅管理员可用的命名路由', async () => {
    getSession.mockResolvedValue(staffSession(['page.tutorial']));
    const { access, router } = await setup();

    for (const path of [
      '/manage/brands/demo/batches/batch-1/preview',
      '/manage/brands/demo/models/model-1',
      '/manage/models/demo/model-1/scan-preview',
      '/manage/jobs/export-1',
      '/manage/team/audit/event-1',
      '/manage/team/members',
    ]) {
      await router.push(path);
      expect(router.currentRoute.value.path).toBe(tutorial);
    }
    expect(access.accessMenus.map((menu) => menu.path)).toEqual([tutorial]);
    await router.push({ name: 'BrandManagement' });
    expect(router.currentRoute.value.path).toBe(tutorial);
  });

  it('所有页面关闭时进入已登录的提示页，仍能正常退出', async () => {
    getSession.mockResolvedValue(staffSession([]));
    vi.mocked(logoutApi).mockResolvedValue(undefined);
    const { access, auth, router } = await setup();

    await router.push(workspace);
    expect(router.currentRoute.value.path).toBe(NO_PAGE_ACCESS_PATH);
    expect(access.accessMenus).toEqual([]);
    expect(auth.session?.user.id).toBe('test-user');

    await auth.logout();
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(auth.session).toBeNull();
  });

  it('会话刷新后关闭已撤权的工作台历史标签，并跳到仍可访问的页面', async () => {
    getSession.mockResolvedValue(
      staffSession(['page.workspace', 'page.tutorial']),
    );
    const { auth, router, tabbar } = await setup();
    await router.push(workspace);
    tabbar.addTab(router.currentRoute.value);
    expect(tabbar.getTabs.map((tab) => tab.path)).toContain(workspace);

    getSession.mockResolvedValue(staffSession(['page.tutorial']));
    await auth.refreshAccess();

    expect(router.currentRoute.value.path).toBe(tutorial);
    expect(tabbar.getTabs.map((tab) => tab.path)).not.toContain(workspace);
  });

  it('保留管理员和旧会话的默认工作台入口', async () => {
    getSession.mockResolvedValue(staffSession());
    const { router } = await setup();
    await router.push(workspace);
    expect(router.currentRoute.value.path).toBe(workspace);

    getSession.mockResolvedValue(staffSession([], 'admin'));
    const { access, router: adminRouter } = await setup();
    await adminRouter.push(workspace);
    expect(adminRouter.currentRoute.value.path).toBe(workspace);
    expect(access.accessMenus.map((menu) => menu.path)).toContain(tutorial);
  });
});
