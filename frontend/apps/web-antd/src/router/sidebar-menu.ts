import type { MenuRecordRaw } from '@vben/types';

import { unreadCount } from '#/api/core/notifications';

function flattenSidebarMenus(menus: MenuRecordRaw[]): MenuRecordRaw[] {
  return menus.flatMap((menu) => {
    if (menu.children?.length) {
      return flattenSidebarMenus(menu.children);
    }

    const item = { ...menu, children: [], parent: undefined, parents: undefined };
    if (item.path !== '/manage/messages') {
      return [item];
    }

    return [
      {
        ...item,
        get badge() {
          const count = unreadCount.value;
          if (count <= 0) return undefined;
          return count > 99 ? '99+' : String(count);
        },
      },
    ];
  });
}

export { flattenSidebarMenus };
