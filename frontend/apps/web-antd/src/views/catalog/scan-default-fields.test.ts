import type { ScanSectionDefaults } from '#/api/core/brand-page-template';

import { createApp, h, nextTick, shallowRef } from 'vue';

import { describe, expect, it, vi } from 'vitest';

import ScanDefaultFields from './scan-default-fields.vue';

vi.mock('#/locales', () => ({ $t: (key: string) => key }));

describe('品牌扫码页默认字段', () => {
  it('直接显示预设标题，编辑、清空、排序及删除只更新当前草稿', async () => {
    const initial = {
      title: '',
      items: [
        {
          id: crypto.randomUUID(),
          label: '原材料',
          value: 'Lithium',
          visible: true,
        },
      ],
    };
    const draft = shallowRef<ScanSectionDefaults>(initial);
    const container = document.createElement('div');
    const app = createApp({
      render: () =>
        h(ScanDefaultFields, {
          section: 'composition',
          originalTitle: '化学成分',
          modelValue: draft.value,
          'onUpdate:modelValue': (value) => {
            draft.value = value;
          },
        }),
    });
    document.body.append(container);
    app.mount(container);
    const click = async (selector: string) => {
      const el = container.querySelector<HTMLElement>(selector);
      expect(el).toBeTruthy();
      el?.click();
      await nextTick();
    };
    const fill = async (selector: string, value: string) => {
      const el = container.querySelector<HTMLInputElement>(selector);
      expect(el).toBeTruthy();
      if (!el) return;
      el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      await nextTick();
    };
    try {
      expect(
        container.querySelector<HTMLInputElement>('#default-section-title')
          ?.value,
      ).toBe('化学成分');
      await fill('#default-section-title', '材料');
      await fill('textarea', '');
      await click('button');
      await fill('[aria-label="content-editor.fieldName 2"]', '备注');
      await fill(
        '[aria-label="scan-template.defaultValue 2"]',
        '第一行\n第二行',
      );
      await click('[aria-label="content-editor.moveUp · 备注"]');
      expect(draft.value.items.map(({ value }) => value)).toEqual([
        '第一行\n第二行',
        '',
      ]);
      await click('input[type="checkbox"]');
      expect(draft.value.items[0]?.visible).toBe(false);
      await click('[aria-label="content-editor.remove · 原材料"]');
      await click('[aria-label="content-editor.remove · 备注"]');
      expect(draft.value).toEqual({ items: [], title: '材料' });
      expect(initial.title).toBe('');
      expect(initial.items).toHaveLength(1);
      expect(initial.items[0]?.value).toBe('Lithium');
    } finally {
      app.unmount();
      container.remove();
    }
  });
});
