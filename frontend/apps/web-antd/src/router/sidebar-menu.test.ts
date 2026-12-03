import type { MenuRecordRaw } from '@vben/types';

import { describe, expect, it } from 'vitest';

import { flattenSidebarMenus } from './sidebar-menu';

describe('flattenSidebarMenus', () => {
  it('按现有顺序保留可点击入口和参数，移除菜单层级', () => {
    const list = {
      icon: 'lucide:package',
      name: '型号与批次',
      parent: '/catalog',
      parents: ['/catalog'],
      path: '/catalog/batches',
      query: { status: 'draft' },
    };
    const menus: MenuRecordRaw[] = [
      { name: '工作台', path: '/dashboard/workspace' },
      {
        children: [list, { name: '品牌资料', path: '/catalog/profile' }],
        name: '品牌管理',
        path: '/catalog',
      },
      { name: '文件库', path: '/files' },
    ];

    const result = flattenSidebarMenus(menus);

    expect(result.map((menu) => menu.path)).toEqual([
      '/dashboard/workspace',
      '/catalog/batches',
      '/catalog/profile',
      '/files',
    ]);
    expect(result[1]).toMatchObject({
      icon: list.icon,
      name: list.name,
      query: list.query,
    });
    expect(
      result.every(
        (menu) => !menu.children?.length && !menu.parent && !menu.parents,
      ),
    ).toBe(true);
    expect(menus[1]?.children?.[0]).toBe(list);
    expect(list.parents).toEqual(['/catalog']);
  });
});
