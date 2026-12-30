import type { StaffSession } from '#/api/core/auth';

import { computed, createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { updatePreferences } from '@vben/preferences';
import { initStores, useAccessStore, useTabbarStore } from '@vben/stores';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { getSessionApi, logoutApi } from '#/api/core/auth';
import { unreadCount } from '#/api/core/notifications';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { routes } from '#/router/routes';
import { useAuthStore } from '#/store';
import { useMemberAccess } from '#/views/members/use-member-access';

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
const tutorial = '/help';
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
  it.each([
    ['super_admin', ['editor', 'admin']],
    ['admin', ['editor']],
    ['editor', []],
  ] as const)('%s 的菜单和成员管理范围', async (role, allowed) => {
    getSession.mockResolvedValue(staffSession(undefined, role));
    const { access, router } = await setup();
    await router.push(workspace);
    const staff = useStaffPermissions();
    const members = useMemberAccess();
    expect(staff.superAdministrator.value).toBe(role === 'super_admin');
    expect(staff.administrator.value).toBe(role !== 'editor');
    const paths = access.accessMenus.map((menu) => menu.path);
    for (const path of ['/manage/team/members', '/manage/settings']) {
      expect(paths.includes(path)).toBe(role !== 'editor');
    }
    expect(members.roleOptions.value.map(({ value }) => value)).toEqual(allowed);
    expect(members.canManageMember({ id: 'test-user', role: 'editor' })).toBe(false);
    const roles = ['super_admin', 'admin', 'editor'] as const;
    for (const target of roles) {
      expect(members.canManageMember({ id: 'other', role: target })).toBe(
        allowed.some((value) => value === target),
      );
    }
  });

  it('单独获消息授权后可直达消息中心，未读徽标随消息状态变化', async () => {
    getSession.mockResolvedValue(staffSession(['page.messages']));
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
    getSession.mockResolvedValue(staffSession(['page.files', 'page.messages', 'page.members'], 'admin'));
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

  it('未授权页面及二级入口不可直达，公共教程仍可匿名访问', async () => {
    getSession.mockResolvedValue(staffSession(['page.files']));
    const { access, router } = await setup();

    for (const path of [
      '/manage/brands/demo/batches/batch-1/preview',
      '/manage/models/demo/model-1/scan-preview',
      '/manage/jobs/export-1',
      '/manage/help',
      '/manage/analytics',
      '/manage/reviews',
      '/manage/admin-change-requests/detail',
      '/manage/messages',
      '/manage/team/members',
      '/manage/settings',
    ]) {
      await router.push(path);
      expect(router.currentRoute.value.path).toBe('/manage/files');
    }
    expect(access.accessMenus.map((menu) => menu.path)).toEqual(['/manage/files']);
    await router.push({ name: 'BrandManagement' });
    expect(router.currentRoute.value.path).toBe('/manage/files');
    getSession.mockClear();
    await router.push(tutorial);
    expect(router.currentRoute.value.path).toBe(tutorial);
    expect(getSession).not.toHaveBeenCalled();
  });

  it.each(['editor', 'admin'] as const)('%s 显式清空页面权限时仍可修改个人资料和退出', async (role) => {
    getSession.mockResolvedValue(staffSession([], role));
    vi.mocked(logoutApi).mockResolvedValue(undefined);
    const { access, auth, router } = await setup();

    await router.push(workspace);
    expect(router.currentRoute.value.path).toBe(NO_PAGE_ACCESS_PATH);
    expect(access.accessMenus).toEqual([]);
    await router.push('/manage/me/security');
    expect(router.currentRoute.value.name).toBe('PersonalProfile');
    expect(auth.session?.user.id).toBe('test-user');

    await auth.logout();
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(auth.session).toBeNull();
  });

  it.each(['editor', 'admin'] as const)('%s 刷新权限后关闭已撤销的页面并跳转', async (role) => {
    getSession.mockResolvedValue(
      staffSession(['page.workspace', 'page.tutorial'], role),
    );
    const { auth, router, tabbar } = await setup();
    await router.push(workspace);
    tabbar.addTab(router.currentRoute.value);
    expect(tabbar.getTabs.map((tab) => tab.path)).toContain(workspace);

    getSession.mockResolvedValue(staffSession(['page.models'], role));
    await auth.refreshAccess();

    expect(router.currentRoute.value.path).toBe('/manage/models');
    expect(tabbar.getTabs.map((tab) => tab.path)).not.toContain(workspace);
  });

  it('总管理员始终保留全部页面，缺省页面字段兼容旧会话', async () => {
    getSession.mockResolvedValue(staffSession());
    const { router } = await setup();
    await router.push(workspace);
    expect(router.currentRoute.value.path).toBe(workspace);

    getSession.mockResolvedValue(staffSession([], 'super_admin'));
    const { access, router: adminRouter } = await setup();
    await adminRouter.push(workspace);
    expect(adminRouter.currentRoute.value.path).toBe(workspace);
    expect(access.accessMenus.map((menu) => menu.path)).toContain(tutorial);
  });

  it.each(['admin', 'editor'] as const)('总管理员会话换成 %s 后按新身份重建菜单和操作权限', async (role) => {
    getSession.mockResolvedValue(staffSession([], 'super_admin'));
    const { access, auth, router } = await setup();
    await router.push(workspace);
    const staff = useStaffPermissions();
    expect(staff.superAdministrator.value).toBe(true);
    const next = staffSession(['page.models'], role);
    next.id = 'next-session';
    next.user.id = 'other-user';
    getSession.mockResolvedValue(next);
    await router.push('/manage/settings');
    expect(auth.session?.user.id).toBe('other-user');
    expect(staff.superAdministrator.value).toBe(false);
    expect(staff.administrator.value).toBe(role === 'admin');
    expect(staff.allows('model.create')).toBe(false);
    expect(access.accessMenus.map((item) => item.path)).toEqual(['/manage/models']);
    expect(router.currentRoute.value.path).toBe('/manage/models');
  });

  it('普通管理员只显示获授权的管理入口，不因角色绕过操作权限', async () => {
    getSession.mockResolvedValue(staffSession(['page.members', 'page.models'], 'admin'));
    const { access, router } = await setup();
    await router.push('/manage/settings');
    expect(router.currentRoute.value.path).toBe('/manage/models');
    expect(access.accessMenus.map((item) => item.path)).toEqual(['/manage/models', '/manage/team/members']);
    const staff = useStaffPermissions();
    expect(staff.administrator.value).toBe(true);
    expect(staff.allows('model.create')).toBe(false);
    expect(staff.allowsPage('page.settings')).toBe(false);
  });

  it('维护专员不允许获取成员管理和系统设置入口', async () => {
    getSession.mockResolvedValue(staffSession(['page.members', 'page.settings', 'page.analytics']));
    const { access, router } = await setup();
    await router.push('/manage/team/members');
    expect(router.currentRoute.value.path).toBe('/manage/analytics');
    expect(access.accessMenus.map((item) => item.path)).toEqual(['/manage/analytics']);
  });
});
