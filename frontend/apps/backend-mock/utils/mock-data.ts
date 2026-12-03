export const localUser = {
  id: 1,
  username: 'admin',
  realName: '本地管理员',
  roles: ['admin'],
  homePath: '/dashboard/workspace',
};

export const workspaceMenu = {
  name: 'Workspace',
  path: localUser.homePath,
  component: '/dashboard/workspace/index',
  meta: {
    affixTab: true,
    icon: 'lucide:layout-dashboard',
    title: 'page.dashboard.workspace',
  },
};
