import type { MenuRecordRaw } from '@vben/types';

function flattenSidebarMenus(menus: MenuRecordRaw[]): MenuRecordRaw[] {
  return menus.flatMap((menu) => {
    if (menu.children?.length) {
      return flattenSidebarMenus(menu.children);
    }

    return [{ ...menu, children: [], parent: undefined, parents: undefined }];
  });
}

export { flattenSidebarMenus };
