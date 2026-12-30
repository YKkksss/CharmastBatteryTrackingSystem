import { describe, expect, it } from 'vitest';

import { modelLabel } from './model-label';

describe('型号选项', () => {
  it('同名型号按工厂型号区分，保留品牌型号原文', () => {
    expect(modelLabel('CM100', ' F001 ')).toBe('CM100（F001）');
    expect(modelLabel('CM100', 'F002')).toBe('CM100（F002）');
    expect(modelLabel('CM100', '0')).toBe('CM100（0）');
  });

  it.each([undefined, null, '', '  ', '\t　'])(
    '无工厂型号时不显示括号 %s',
    (factory) => {
      expect(modelLabel('CM100', factory)).toBe('CM100');
    },
  );
});
