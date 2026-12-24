import type { StaffSession } from '#/api/core/auth';

import { createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { initStores, useAccessStore, useUserStore } from '@vben/stores';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { getSessionApi, loginApi, logoutApi } from '#/api/core/auth';
import { routes } from '#/router/routes';

import { useAuthStore } from './auth';

vi.mock('#/api/core/auth', () => ({
  getSessionApi: vi.fn(),
  loginApi: vi.fn(),
  logoutApi: vi.fn(),
}));

vi.mock('#/router/routes', () => {
  const component = { render: () => null };
  return {
    routes: [
      { component, path: '/' },
      { component, path: '/auth/login' },
      {
        component,
        name: 'SessionUnavailable',
        path: '/auth/session-unavailable',
      },
      { component, path: '/catalog/batches' },
    ],
  };
});

const getSession = vi.mocked(getSessionApi);

function staffSession(): StaffSession {
  const time = new Date().toISOString();
  return {
    capabilities: [],
    created_at: time,
    current: true,
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    id: 'session-1',
    last_seen_at: time,
    mfa_verified_at: null,
    user: {
      display_name: '测试维护员',
      id: 'staff-1',
      role: 'editor',
      status: 'active',
      username: 'test-editor',
    },
  };
}

async function setupAuth(path = '/catalog/batches') {
  const app = createApp({ render: () => null });
  const router = createRouter({ history: createMemoryHistory(), routes });
  await initStores(app, { namespace: 'session-recovery-tests' });
  app.use(router);
  await router.replace(path);
  return {
    access: app.runWithContext(useAccessStore),
    auth: app.runWithContext(useAuthStore),
    router,
    user: app.runWithContext(useUserStore),
  };
}

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
});

describe('员工登录会话恢复', () => {
  it('强制恢复时不复用登录前仍在等待的匿名会话请求', async () => {
    const { auth } = await setupAuth();
    const pending = Promise.withResolvers<StaffSession>();
    getSession.mockReturnValueOnce(pending.promise).mockResolvedValueOnce(staffSession());

    void auth.restoreSession();
    const forced = auth.restoreSession(true);
    pending.reject({ response: { status: 401 } });

    await expect(forced).resolves.toMatchObject({ status: 'authenticated' });
    expect(getSession).toHaveBeenCalledTimes(2);
  });

  it.each([
    { error: { response: { status: 502 } }, name: '代理返回 502' },
    { error: new TypeError('Network Error'), name: '网络断开' },
  ])('首次恢复时$name，可以在当前页面重新验证', async ({ error }) => {
    const { auth, user } = await setupAuth();
    const session = staffSession();
    getSession.mockRejectedValueOnce(error).mockResolvedValueOnce(session);

    await expect(auth.restoreSession()).resolves.toEqual({
      status: 'unavailable',
    });
    expect(user.userInfo).toBeNull();
    await expect(auth.restoreSession()).resolves.toEqual({
      session,
      status: 'authenticated',
    });
    expect(user.userInfo?.userId).toBe(session.user.id);
    expect(auth.sessionError).toBe('');
    expect(getSession).toHaveBeenCalledTimes(2);
  });

  it('服务暂不可用时保留已验证的会话、用户和菜单权限', async () => {
    const { access, auth, user } = await setupAuth();
    const session = staffSession();
    getSession
      .mockResolvedValueOnce(session)
      .mockRejectedValueOnce({ response: { status: 503 } })
      .mockResolvedValueOnce(session);

    await auth.restoreSession();
    access.setIsAccessChecked(true);
    await expect(auth.restoreSession(true)).resolves.toEqual({
      status: 'unavailable',
    });
    expect(auth.session).toMatchObject({ id: session.id });
    expect(user.userInfo?.userId).toBe(session.user.id);
    expect(access.isAccessChecked).toBe(true);
    await expect(auth.restoreSession()).resolves.toEqual({
      session,
      status: 'authenticated',
    });
    expect(getSession).toHaveBeenCalledTimes(3);
  });

  it('会话接口返回 401 时清除现有会话并缓存未登录状态', async () => {
    const { access, auth, user } = await setupAuth();
    getSession
      .mockResolvedValueOnce(staffSession())
      .mockRejectedValueOnce({ response: { status: 401 } });

    await auth.restoreSession();
    access.setIsAccessChecked(true);
    await expect(auth.restoreSession(true)).resolves.toEqual({
      status: 'anonymous',
    });
    expect(auth.session).toBeNull();
    expect(user.userInfo).toBeNull();
    expect(access.isAccessChecked).toBe(false);
    await expect(auth.restoreSession()).resolves.toEqual({
      status: 'anonymous',
    });
    expect(getSession).toHaveBeenCalledTimes(2);
  });

  it('退出后丢弃退出前仍在等待的会话验证结果', async () => {
    const { auth, router, user } = await setupAuth();
    const session = staffSession();
    const pending = Promise.withResolvers<StaffSession>();
    getSession
      .mockResolvedValueOnce(session)
      .mockReturnValueOnce(pending.promise);
    vi.mocked(logoutApi).mockResolvedValueOnce(undefined);

    await auth.restoreSession();
    const oldRequest = auth.restoreSession(true);
    await auth.logout();
    pending.resolve(session);
    await oldRequest;

    expect(auth.session).toBeNull();
    expect(user.userInfo).toBeNull();
    expect(router.currentRoute.value.path).toBe('/auth/login');
    await expect(auth.restoreSession()).resolves.toEqual({
      status: 'anonymous',
    });
    expect(getSession).toHaveBeenCalledTimes(2);
  });

  it('密码提交成功后遇到 502 时保留原目标并提示重新连接', async () => {
    const destination = '/catalog/batches?status=draft#batch';
    const { auth, router } = await setupAuth(
      `/auth/login?redirect=${encodeURIComponent(destination)}`,
    );
    const session = staffSession();
    vi.mocked(loginApi).mockResolvedValueOnce({
      expires_at: session.expires_at,
      step: 'authenticated',
      user: session.user,
    });
    getSession.mockRejectedValueOnce({ response: { status: 502 } });

    await auth.authLogin({
      encrypted_password: 'test-ciphertext',
      question: 'test-question',
      answer: 9,
      username: 'test-editor',
    });

    expect(router.currentRoute.value.name).toBe('SessionUnavailable');
    expect(router.currentRoute.value.query.redirect).toBe(destination);
    expect(loginApi).toHaveBeenCalledTimes(1);
  });
});
