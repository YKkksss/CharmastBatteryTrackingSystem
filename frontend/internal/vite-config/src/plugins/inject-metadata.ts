import type { PluginOption } from 'vite';

import { readPackageJSON } from '@vben/node-utils';

async function viteMetadataPlugin(
  root = process.cwd(),
): Promise<PluginOption> {
  const { version } = await readPackageJSON(root);
  return {
    config: () => ({
      define: {
        'import.meta.env.VITE_APP_VERSION': JSON.stringify(version),
      },
    }),
    enforce: 'post',
    name: 'vite:inject-metadata',
  };
}

export { viteMetadataPlugin };
