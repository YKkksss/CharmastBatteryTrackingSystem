import type { StaffSession } from '#/api/core/auth';

import { computed, createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { updatePreferences } from '@vben/preferences';
import { initStores, useAccessStore, useTabbarStore } from '@vben/stores';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { getSessionApi, logoutApi } from '#/api/core/auth';
import { unreadCount } from '#/api/core/notifications';
import { routes } from '#/router/routes';
import { useAuthStore } from '#/store';

import { createRouterGuard } from './guard';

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
const messages = '/manage/messages';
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
  it('未获页面授权的维护专员可直达消息中心，未读徽标随消息状态变化', async () => {
    getSession.mockResolvedValue(staffSession([]));
    const { access, router } = await setup();

    await router.push(messages);
    expect(router.currentRoute.value.name).toBe('MessageCenter');
    expect(router.currentRoute.value.meta.title).toBe('page.messages.title');
    const menu = access.getMenuByPath(messages);
    expect(menu?.name).toBe('page.messages.title');
    const badge = computed(() => menu?.badge);
    unreadCount.value = 5;
    expect(badge.value).toBe('5');
    unreadCount.value = 100;
    expect(badge.value).toBe('99+');
    unreadCount.value = 0;
    expect(badge.value).toBeUndefined();
  });

  it('管理员侧栏在文件库与成员角色管理之间显示消息中心', async () => {
    getSession.mockResolvedValue(staffSession([], 'admin'));
    const { access, router } = await setup();

    await router.push(messages);
    expect(router.currentRoute.value.name).toBe('MessageCenter');
    const paths = access.accessMenus.map((menu) => menu.path);
    const index = paths.indexOf(messages);
    expect(paths.slice(index - 1, index + 2)).toEqual([
      '/manage/files',
      messages,
      '/manage/team/members',
    ]);
  });

  it('旧会话带部分页面许可时仍能访问品牌业务页面', async () => {
    getSession.mockResolvedValue(staffSession(['page.tutorial']));
    const { access, router } = await setup();

    for (const path of [
      '/manage/brands/demo/batches/batch-1/preview',
      '/manage/models/demo/model-1/scan-preview',
      '/manage/jobs/export-1',
    ]) {
      await router.push(path);
      expect(router.currentRoute.value.path).toBe(path);
    }
    expect(access.accessMenus.map((menu) => menu.path)).toEqual(
      expect.arrayContaining([workspace, tutorial]),
    );
    await router.push({ name: 'BrandManagement' });
    expect(router.currentRoute.value.name).toBe('BrandManagement');
    await router.push('/manage/team/members');
    expect(router.currentRoute.value.path).toBe(workspace);
  });

  it('旧会话未选页面时仍能进入工作台并退出', async () => {
    getSession.mockResolvedValue(staffSession([]));
    vi.mocked(logoutApi).mockResolvedValue(undefined);
    const { access, auth, router } = await setup();

    await router.push(workspace);
    expect(router.currentRoute.value.path).toBe(workspace);
    expect(access.accessMenus.map((menu) => menu.path)).toContain(workspace);
    expect(auth.session?.user.id).toBe('test-user');

    await auth.logout();
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(auth.session).toBeNull();
  });

  it('会话刷新后继续保留只读业务页面及其标签', async () => {
    getSession.mockResolvedValue(
      staffSession(['page.workspace', 'page.tutorial']),
    );
    const { auth, router, tabbar } = await setup();
    await router.push(workspace);
    tabbar.addTab(router.currentRoute.value);
    expect(tabbar.getTabs.map((tab) => tab.path)).toContain(workspace);

    getSession.mockResolvedValue(staffSession(['page.tutorial']));
    await auth.refreshAccess();

    expect(router.currentRoute.value.path).toBe(workspace);
    expect(tabbar.getTabs.map((tab) => tab.path)).toContain(workspace);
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
