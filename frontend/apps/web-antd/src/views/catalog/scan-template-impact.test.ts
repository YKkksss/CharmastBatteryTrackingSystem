import { createApp, h, nextTick } from 'vue';

import { expect, it, vi } from 'vitest';

import ScanTemplateImpact from './scan-template-impact.vue';

vi.mock('#/locales', () => ({ $t: (key: string) => key }));

it.each([0, 1])('审核影响范围用两列表格展示，适用型号数为 %i', async (count) => {
  const root = document.createElement('div');
  const app = createApp({
    render: () =>
      h(ScanTemplateImpact, {
        error: '',
        loading: false,
        result: {
          impact: {
            affects_future_codes: count > 0,
            brand_id: 'brand',
            brand_name: 'charmast',
            existing_pages_updated: 0,
            models: count ? [{ brand_model: 'CW9', id: 'model' }] : [],
            operation: count ? 'activate' : 'delete',
          },
        },
      }),
  });
  app.mount(root);
  try {
    await nextTick();
    const table = root.querySelector('table');
    expect(Array.from(table!.rows, (row) =>
      Array.from(row.cells, (cell) => cell.textContent?.trim()),
    )).toEqual([
      ['catalog.brand', 'charmast'],
      ['template-impact.models', String(count)],
      ['template-impact.existingPages', '0'],
    ]);
    expect(root.textContent?.includes('CW9')).toBe(count > 0);
  } finally {
    app.unmount();
  }
});
