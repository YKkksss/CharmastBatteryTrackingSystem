import { message } from 'ant-design-vue';
import MockAdapter from 'axios-mock-adapter';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { requestClient } from '#/api/request';

import {
  getMemberDialogError,
  listMembers,
  readMemberPermissions,
} from './members';

vi.mock('@vben/hooks', () => ({
  useAppConfig: () => ({ apiURL: '/api/v1' }),
}));

vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('ant-design-vue', () => ({ message: { error: vi.fn() } }));

const adapter = new MockAdapter(requestClient.instance);
const path = '/team/users/member-1/permissions';

afterEach(() => {
  adapter.reset();
  vi.clearAllMocks();
});

describe('成员管理错误反馈', () => {
  it.each([
    {
      body: { code: 'RESOURCE_NOT_FOUND', message: '资源不存在' },
      expected: 'members.managementUnavailable',
    },
    {
      body: { code: 'MEMBER_NOT_FOUND', message: '没有找到该成员。' },
      expected: 'members.memberNotFound',
    },
    {
      body: { code: 'RESOURCE_NOT_FOUND', message: '没有找到该成员。' },
      expected: 'members.memberNotFound',
    },
  ])(
    '在弹窗识别 $body.code $body.message，并跳过全局提示',
    async ({ body, expected }) => {
      adapter.onGet(path).reply(404, body);

      const error = await readMemberPermissions('member-1').catch(
        (reason) => reason,
      );

      expect(getMemberDialogError(error, '加载失败')).toBe(expected);
      expect(message.error).not.toHaveBeenCalled();
    },
  );

  it('维护专员列表查询失败时由页面显示错误', async () => {
    const query = {
      page: 1,
      page_size: 20,
      q: 'staff',
      role: 'editor',
    } as const;
    adapter.onGet('/team/users', { params: query }).reply(500);

    await expect(
      listMembers(query, new AbortController().signal),
    ).rejects.toMatchObject({
      response: { status: 500 },
    });

    expect(message.error).not.toHaveBeenCalled();
  });

  it('保留其他请求的全局错误提示', async () => {
    adapter.onGet(path).reply(404, { message: '资源不存在' });

    await expect(requestClient.get(path)).rejects.toMatchObject({
      response: { status: 404 },
    });

    expect(message.error).toHaveBeenCalledWith('资源不存在');
  });
});
