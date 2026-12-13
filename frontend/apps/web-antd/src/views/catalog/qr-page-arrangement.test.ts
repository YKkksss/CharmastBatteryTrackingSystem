import type { ScanPageLayout } from '#/api/core/brand-page-template';
import type { ContentInput } from '#/api/core/product-content';

import { describe, expect, it } from 'vitest';

import { effectiveQrLayout, updateQrLayout } from './qr-page-arrangement';

function legacyQr(): ContentInput {
  return {
    attachments: [
      {
        description: '',
        display_name: '说明书',
        slot_key: 'manual',
        visible: false,
      },
    ],
    basic_info: {},
    content: {
      basic_hidden: ['rated_capacity'],
      custom_sections: [
        {
          fields: [
            {
              id: 'custom',
              kind: 'text',
              label: '补充信息',
              value: '保留内容',
              visible: false,
            },
          ],
          id: 'custom-section',
          title: '补充',
          visible: false,
        },
      ],
      order: ['manufacturer', 'basic', 'composition', 'custom-section'],
      removed_sections: ['waste'],
      sections: {
        composition: {
          custom: [],
          fields: {},
          groups: {
            components: [
              {
                id: 'legacy-row',
                values: { name: '保留的成分' },
                visible: false,
              },
              {
                id: 'layout-row',
                values: { name: '模板隐藏的成分' },
                visible: true,
              },
            ],
          },
          title: '',
          visible: true,
        },
        manufacturer: {
          custom: [],
          fields: { phone: { value: '10001', visible: false } },
          groups: {},
          title: '',
          visible: true,
        },
        summary: {
          custom: [],
          fields: {},
          groups: {},
          title: '',
          visible: false,
        },
      },
    },
    locale: 'zh-CN',
  };
}

describe('二维码排版继承已有扫码页设置', () => {
  it('反映旧版和模板共同决定的显隐，修改配色时保存原有顺序和资料', () => {
    const form = legacyQr();
    const saved: ScanPageLayout = {
      hidden_fields: { manufacturer: ['name'] },
      hidden_rows: { 'composition.components': ['layout-row'] },
    };
    const original = structuredClone(form);
    const layout = effectiveQrLayout(form, saved);

    expect(layout.section_order).toEqual(form.content.order);
    expect(layout.hidden_sections).toEqual(['summary', 'custom-section']);
    expect(layout.field_order?.basic?.slice(0, 6)).toEqual([
      'product_name',
      'battery_category',
      'chemistry',
      'model',
      'factory_model',
      'brand_name',
    ]);
    expect(layout.hidden_fields).toEqual({
      basic: ['rated_capacity'],
      'custom-section': ['custom'],
      manufacturer: ['name', 'phone'],
      specifications: ['rated_capacity'],
    });
    expect(layout.hidden_rows).toEqual({
      'composition.components': ['layout-row', 'legacy-row'],
    });
    expect(layout.hidden_attachments).toEqual(['manual']);
    expect(
      updateQrLayout(form, saved, {
        ...layout,
        colors: { heading: '#103366' },
      }),
    ).toEqual({
      ...saved,
      colors: { heading: '#103366' },
    });
    expect(form).toEqual(original);
  });

  it('用一处操作恢复旧字段、表格行与附件，同时保留其他项的设置', () => {
    const form = legacyQr();
    const saved: ScanPageLayout = {
      hidden_fields: { manufacturer: ['name'] },
      hidden_rows: { 'composition.components': ['layout-row'] },
    };
    const layout = effectiveQrLayout(form, saved);
    const changed = updateQrLayout(form, saved, {
      ...layout,
      hidden_attachments: [],
      hidden_fields: {
        ...layout.hidden_fields,
        'custom-section': [],
        manufacturer: ['name'],
      },
      hidden_rows: { 'composition.components': [] },
      hidden_sections: ['summary'],
    });

    expect(changed.hidden_fields).toEqual({ manufacturer: ['name'] });
    expect(changed.hidden_attachments).toBeUndefined();
    expect(changed.hidden_rows).toBeUndefined();
    expect(form.content.sections.manufacturer?.fields.phone).toEqual({
      value: '10001',
      visible: true,
    });
    expect(
      form.content.sections.composition?.groups.components?.map(
        (row) => row.visible,
      ),
    ).toEqual([true, true]);
    expect(form.content.custom_sections[0]?.visible).toBe(true);
    expect(form.content.custom_sections[0]?.fields[0]).toMatchObject({
      value: '保留内容',
      visible: true,
    });
    expect(form.attachments[0]?.visible).toBe(true);
    expect(form.content.removed_sections).toEqual(['waste']);
    expect(form.content.sections.summary?.visible).toBe(false);
  });

  it('恢复电池特性栏中的容量时保留基本信息中的旧隐藏设置', () => {
    const form = legacyQr();
    const layout = effectiveQrLayout(form, {});
    const changed = updateQrLayout(
      form,
      {},
      {
        ...layout,
        hidden_fields: { ...layout.hidden_fields, specifications: [] },
      },
    );
    expect(form.content.basic_hidden).toEqual([]);
    expect(effectiveQrLayout(form, changed).hidden_fields).toMatchObject({
      basic: ['rated_capacity'],
    });
    expect(
      effectiveQrLayout(form, changed).hidden_fields?.specifications,
    ).toBeUndefined();
  });

  it('保存调整后的正文顺序并保留尚未调整的字段默认分组', () => {
    const form = legacyQr();
    const layout = effectiveQrLayout(form, {});
    const changed = updateQrLayout(
      form,
      {},
      {
        ...layout,
        section_order: [
          'summary',
          'basic',
          'manufacturer',
          'composition',
          'custom-section',
        ],
      },
    );
    expect(form.content.order).toEqual([
      'basic',
      'manufacturer',
      'composition',
      'custom-section',
    ]);
    expect(changed.section_order).toBeUndefined();
    expect(changed.field_order).toBeUndefined();
    expect(effectiveQrLayout(form, changed).hidden_sections).toContain(
      'summary',
    );
  });

  it('移回原来的颜色时仍用原有配置键顺序对比草稿', () => {
    const form = legacyQr();
    const saved: ScanPageLayout = {
      field_order: { manufacturer: ['phone', 'name'] },
      title: '原有标题',
      variant: 'wide',
    };
    const changed = updateQrLayout(form, saved, {
      ...effectiveQrLayout(form, saved),
      colors: { heading: '#103366' },
    });
    const restored = updateQrLayout(form, changed, {
      ...effectiveQrLayout(form, changed),
      colors: undefined,
    });
    expect(JSON.stringify(restored)).toBe(JSON.stringify(saved));
  });
});
