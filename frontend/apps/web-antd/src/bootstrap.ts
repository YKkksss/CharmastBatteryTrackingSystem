import { createApp, watchEffect } from 'vue';

import { registerAccessDirective } from '@vben/access';
import { registerLoadingDirective } from '@vben/common-ui/es/loading';
import { preferences } from '@vben/preferences';
import { initStores, useTabbarStore } from '@vben/stores';
import '@vben/styles';
import '@vben/styles/antd';

import { useTitle } from '@vueuse/core';

import { $t, setupI18n } from '#/locales';

import { initComponentAdapter } from './adapter/component';
import { initSetupVbenForm } from './adapter/form';
import App from './app.vue';
import { loadPlatform, platform } from './api/core/platform';
import { router } from './router';
import './styles/dialog-forms.css';
import './styles/staff-tables.css';
import './styles/workbench-controls.css';

async function bootstrap(namespace: string) {
  // 初始化组件适配器
  await initComponentAdapter();

  // 初始化表单组件
  await initSetupVbenForm();

  // // 设置弹窗的默认配置
  // setDefaultModalProps({
  //   fullscreenButton: false,
  // });
  // // 设置抽屉的默认配置
  // setDefaultDrawerProps({
  //   zIndex: 1020,
  // });

  const app = createApp(App);

  // 注册v-loading指令
  registerLoadingDirective(app, {
    loading: 'loading', // 在这里可以自定义指令名称，也可以明确提供false表示不注册这个指令
    spinning: 'spinning',
  });

  // 国际化 i18n 配置
  await setupI18n(app);

  // 配置 pinia-tore
  await initStores(app, { namespace });
  useTabbarStore().$patch((state) => {
    state.tabs = state.tabs.filter((tab) => tab.path !== '/dashboard');
    state.visitHistory.remove('/dashboard');
  });

  // 安装权限指令
  registerAccessDirective(app);

  // 初始化 tippy
  const { initTippy } = await import('@vben/common-ui/es/tippy');
  initTippy(app);

  // 配置路由及路由守卫
  app.use(router);

  // 配置Motion插件
  const { MotionPlugin } = await import('@vben/plugins/motion');
  app.use(MotionPlugin);

  // 动态更新标题
  const documentTitle = useTitle();
  void loadPlatform();
  watchEffect(() => {
    const { title, name, favicon } = platform.value.appearance;
    const icon =
      document.querySelector<HTMLLinkElement>('link[rel="icon"]') ||
      document.createElement('link');
    icon.rel = 'icon';
    if (favicon) {
      icon.href = favicon;
      if (!icon.isConnected) document.head.append(icon);
    } else if (icon.href.startsWith('data:')) icon.remove();
    const route = router.currentRoute.value;
    const routeTitle =
      preferences.app.dynamicTitle && route.name !== 'Login'
        ? route.meta.title
        : undefined;
    documentTitle.value = routeTitle
      ? `${$t(routeTitle)} - ${title || name}`
      : title || name;
  });

  app.mount('#app');
}

export { bootstrap };
