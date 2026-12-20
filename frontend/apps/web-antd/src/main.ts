import {
  initPreferences,
  preferences,
  updatePreferences,
} from '@vben/preferences';
import { unmountGlobalLoading } from '@vben/utils';

import { overridesPreferences } from './preferences';

async function initApplication() {
  const env = import.meta.env.PROD ? 'prod' : 'dev';
  const appVersion = import.meta.env.VITE_APP_VERSION;
  const namespace = `${import.meta.env.VITE_APP_NAMESPACE}-${appVersion}-${env}`;

  await initPreferences({ namespace, overrides: overridesPreferences });
  const order = preferences.widget.order.filter(
    (key) => key !== 'notification' && key !== 'logoutBtn',
  );
  updatePreferences({
    app: { name: import.meta.env.VITE_APP_TITLE },
    widget: {
      ...overridesPreferences.widget,
      order: [...order, 'notification', 'logoutBtn'],
    },
  });

  const { bootstrap } = await import('./bootstrap');
  await bootstrap(namespace);
  unmountGlobalLoading();
}

void initApplication();
