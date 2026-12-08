import type { ModelImportPreview } from '#/api/core/model-import';

import { describe, expect, it } from 'vitest';

import {
  fileIssue,
  prepareImport,
  reviewImportRow,
} from './model-import-batch';

function preview(): ModelImportPreview {
  return {
    brand_id: 'veger',
    files: [],
    items: [
      {
        filename: '产品.xlsx',
        sheet: '产品信息录入表',
        row: 5,
        brand_id: 'veger',
        brand_name: 'VEGER',
        brand_source: 'workbook',
        brand_model: ' V009 ',
        brand_hint: 'VEGER',
        batch_number: '00067-A',
        manufacture_month: '2026-12',
        color_names: ['黑', '白', '蓝'],
        factory_model: '',
        locale: 'en',
        basic_info: {
          battery_category: 'Portable',
          product_name: 'Power bank',
          manufacture_location: 'Dongguan',
          rated_voltage: '3.7V',
        },
        content: {},
        errors: [],
        warnings: [],
      },
    ],
  };
}

describe('型号 Excel 整批导入', () => {
  it('保留品牌、原始批号、制造年月和同一型号的全部颜色', () => {
    const result = prepareImport(preview());
    expect(result.batch?.fallback_brand_id).toBeUndefined();
    expect(result.batch?.items).toMatchObject([
      {
        brand_model: 'V009',
        brand_id: 'veger',
        brand_hint: 'VEGER',
        batch_number: '00067-A',
        manufacture_month: '2026-12',
        color_names: ['黑', '白', '蓝'],
        factory_model: '',
        basic_info: { rated_voltage: '3.7V' },
      },
    ]);
  });
  it('关闭同时生成二维码时只提交品牌和型号的建档信息', () => {
    const { batch } = prepareImport(preview(), undefined, false);
    expect(batch?.generate_qr).toBe(false);
    expect(batch?.items).toEqual([
      {
        filename: '产品.xlsx',
        sheet: '产品信息录入表',
        row: 5,
        brand_id: 'veger',
        brand_hint: 'VEGER',
        brand_model: 'V009',
        existing_model_id: undefined,
      },
    ]);
  });
  it('一次确认包含表内品牌与默认品牌的工作表，保留各自归属', () => {
    const input = preview();
    input.brand_id = null;
    input.items.push({
      ...input.items[0]!,
      filename: '无品牌.xlsx',
      brand_id: 'charmast',
      brand_hint: undefined,
      brand_name: 'Charmast',
      brand_source: 'fallback',
    });
    const { batch, problems } = prepareImport(input, 'charmast');
    expect(problems).toEqual([]);
    expect(batch?.fallback_brand_id).toBe('charmast');
    expect(batch?.items).toMatchObject([
      { brand_id: 'veger', brand_hint: 'VEGER' },
      { brand_id: 'charmast', filename: '无品牌.xlsx' },
    ]);
    const payload = JSON.parse(JSON.stringify(batch));
    expect(payload.items[1]).not.toHaveProperty('brand_hint');
    expect(payload.items[1]).not.toHaveProperty('brand_name');
    expect(payload.items[1]).not.toHaveProperty('brand_source');
  });
  it('颜色留空时不补默认色，原表批号及年月仍提交给服务端', () => {
    const input = preview();
    input.items[0]!.color_names = [];
    expect(prepareImport(input).batch?.items).toMatchObject([
      {
        color_names: [],
        batch_number: '00067-A',
        manufacture_month: '2026-12',
      },
    ]);
  });
  it.each([
    ['', ''],
    ['00067-A', ''],
    ['', '2026-12'],
  ])('未填颜色时允许批号和年月分别留空 [%s, %s]', (number, month) => {
    const input = preview();
    Object.assign(input.items[0]!, {
      color_names: [],
      color_matches: [],
      existing_model_id: null,
      batch_number: number,
      manufacture_month: month,
    });
    expect(prepareImport(input).batch?.items[0]).toMatchObject({
      batch_number: number,
      manufacture_month: month,
      color_matches: [],
      existing_model_id: null,
    });
  });
  it('确认导入时原样传递匹配结果，保留新增和复用颜色的顺序', () => {
    const input = preview();
    const row = input.items[0]!;
    row.existing_model_id = 'model-1';
    row.batch_number = '';
    row.manufacture_month = '';
    row.planned_batch_count = 0;
    row.color_matches = row.color_names.map((name, i) => ({
      name,
      variant_id: i === 1 ? 'variant-1' : null,
    }));
    const item = prepareImport(input).batch?.items[0];
    expect(item).toMatchObject({
      batch_number: '',
      color_names: ['黑', '白', '蓝'],
      existing_model_id: 'model-1',
      color_matches: row.color_matches,
      manufacture_month: '',
    });
    expect(item).not.toHaveProperty('planned_batch_count');
    expect(item).not.toHaveProperty('warnings');
    expect(item).not.toHaveProperty('errors');
  });
  it('预检显示易错单元格原文并标红，不提交核对字段', () => {
    const input = preview();
    const row = input.items[0]!;
    row.review_fields = [
      { cell: 'C2', label: '电芯型号及供应商', value: 'TY 1066280' },
      { cell: 'C28', label: '回收料含量', value: 'UN38.3-009' },
    ];
    row.errors = ['C28「回收料含量」疑似填入 UN38.3 报告编号'];
    expect(reviewImportRow(row).fields).toMatchObject([
      { invalid: false },
      { invalid: true, value: 'UN38.3-009' },
    ]);
    expect(prepareImport(input).batch).toBeUndefined();
    row.errors = [];
    expect(prepareImport(input).batch?.items[0]).not.toHaveProperty(
      'review_fields',
    );
  });
  it('预检发现工作表缺少品牌时不能提交', () => {
    const input = preview();
    delete input.items[0]!.brand_hint;
    input.items[0]!.errors = ['C4 品牌必填'];
    const result = prepareImport(input);
    expect(result.batch).toBeUndefined();
    expect(result.problems).toMatchObject([{ reason: 'C4 品牌必填' }]);
  });
  it('没有品牌或产品工作表时不能提交', () => {
    const input = preview();
    input.items[0]!.brand_id = null;
    expect(prepareImport(input).batch).toBeUndefined();
    input.items = [];
    expect(prepareImport(input).batch).toBeUndefined();
  });
  it('同批中出现坏文件或错误工作表时拦截所有型号并保留定位信息', () => {
    const input = preview();
    input.items.push({
      ...input.items[0]!,
      sheet: '第二张',
      errors: ['C5 型号缺失'],
    });
    expect(prepareImport(input).batch).toBeUndefined();
    input.files.push({ filename: '损坏.xlsx', error: '无法读取' });
    expect(prepareImport(input).problems).toEqual([
      { filename: '损坏.xlsx', reason: '无法读取' },
      { filename: '产品.xlsx', sheet: '第二张', reason: 'C5 型号缺失' },
    ]);
    input.items.pop();
    expect(prepareImport(input).batch).toBeUndefined();
  });
  it('拒绝格式错误、同名、空文件和超限上传', () => {
    const file = (name: string, size = 1) => ({ name, size }) as File;
    const full = file('A.xlsx', 10 * 1024 * 1024);
    expect(fileIssue(full, [])).toBeUndefined();
    expect(fileIssue(file('a.xlsx'), [full])).toBe('duplicateFile');
    expect(fileIssue(file('a.xls'), [])).toBe('wrongFormat');
    expect(fileIssue(file('a.xlsx', 0), [])).toBe('emptyFile');
    expect(fileIssue(file('a.xlsx', full.size + 1), [])).toBe('tooLarge');
    expect(fileIssue(file('b.xlsx'), Array(4).fill(full))).toBe(
      'tooLargeTotal',
    );
    expect(fileIssue(file('b.xlsx'), Array(20).fill(full))).toBe('tooMany');
  });
});
