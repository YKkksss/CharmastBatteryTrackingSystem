import { defineConfig } from '@vben/vite-config';

export default defineConfig(async () => {
  const apiTarget = process.env.PBDMPS_API_TARGET || 'http://127.0.0.1:3000';

  return {
    application: {
      nitroMock: false,
      printInfoMap: {},
    },
    vite: {
      resolve: {
        dedupe: ['vue-router'],
      },
      server: {
        host: '127.0.0.1',
        proxy: {
          '/api': {
            changeOrigin: false,
            target: apiTarget,
          },
        },
      },
    },
  };
});
