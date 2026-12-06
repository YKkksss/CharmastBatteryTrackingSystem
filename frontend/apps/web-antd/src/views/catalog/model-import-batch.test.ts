import type { ModelImportPreview } from '#/api/core/model-import';

import { describe, expect, it } from 'vitest';

import { fileIssue, prepareImport } from './model-import-batch';

function preview(): ModelImportPreview {
  return {
    brand_id: 'veger',
    files: [],
    items: [
      {
        filename: '产品.xlsx',
        sheet: '产品信息录入表',
        row: 5,
        brand_model: ' V009 ',
        brand_hint: 'VEGER',
        factory_model: '',
        locale: 'en',
        basic_info: { rated_voltage: '3.7V' },
        content: {},
        errors: [],
        warnings: ['批号留待建档时维护'],
      },
    ],
  };
}

describe('型号 Excel 整批导入', () => {
  it('保留识别的品牌、选填工厂型号和扫码页资料', () => {
    const result = prepareImport(preview());
    expect(result.batch?.brand).toBe('veger');
    expect(result.batch?.items).toMatchObject([
      {
        brand_model: 'V009',
        brand_hint: 'VEGER',
        factory_model: '',
        basic_info: { rated_voltage: '3.7V' },
      },
    ]);
  });
  it('没有品牌或产品工作表时不能提交', () => {
    const input = preview();
    input.brand_id = null;
    expect(prepareImport(input).batch).toBeUndefined();
    expect(prepareImport(input, 'chosen').batch?.brand).toBe('chosen');
    input.items = [];
    expect(prepareImport(input, 'chosen').batch).toBeUndefined();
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
