import { describe, expect, it } from 'vitest';

import { moveLayoutItem, orderedLayoutItems } from './scan-layout-order';

const options = (keys: string[]) => keys.map((key) => ({ key, label: key }));

describe('扫码页排版', () => {
  it('切换样本后只显示存在的项，移动时保留其他样本的排序', () => {
    const previous = ['a', 'other', 'b'];
    const displayed = orderedLayoutItems(options(['b', 'a', 'c']), previous);
    expect(displayed.map((item) => item.key)).toEqual(['a', 'b', 'c']);
    expect(moveLayoutItem(previous, displayed, 1, -1)).toEqual([
      'b',
      'other',
      'a',
      'c',
    ]);
    expect(previous).toEqual(['a', 'other', 'b']);
  });

  it('边界移动保留原顺序，新资料项依照来源顺序追加', () => {
    const previous = ['b'];
    const displayed = orderedLayoutItems(options(['c', 'b', 'a']), previous);
    expect(displayed.map((item) => item.key)).toEqual(['b', 'c', 'a']);
    expect(moveLayoutItem(previous, displayed, 0, -1)).toEqual(previous);
    expect(moveLayoutItem(previous, displayed, 2, 1)).toEqual(previous);
  });
});
