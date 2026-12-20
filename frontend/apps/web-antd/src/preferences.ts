import { defineOverridesPreferences } from '@vben/preferences';

export const overridesPreferences = defineOverridesPreferences({
  app: {
    defaultAvatar: '',
    defaultHomePath: '/dashboard/workspace',
    loginExpiredMode: 'page',
    name: import.meta.env.VITE_APP_TITLE,
    preferencesButtonPosition: 'user-dropdown',
  },
  copyright: {
    enable: false,
    settingShow: false,
  },
  header: {
    height: 62,
  },
  logo: {
    source: '',
  },
  navigation: {
    split: false,
  },
  sidebar: {
    width: 224,
  },
  tabbar: {
    enable: false,
  },
  theme: {
    colorPrimary: '#2563EB',
    mode: 'light',
    semiDarkSidebar: true,
  },
  widget: {
    languageToggle: false,
    lockScreen: false,
    logoutButtonPosition: 'header',
    notification: true,
    notificationButtonPosition: 'header',
    timezone: false,
  },
});
