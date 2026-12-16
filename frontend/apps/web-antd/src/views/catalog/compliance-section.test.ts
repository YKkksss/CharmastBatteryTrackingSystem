import { describe, expect, it } from 'vitest';

import {
  complianceKeys,
  complianceTitle,
  documentTitle,
  expandHidden,
  expandSections,
  groupedHidden,
  groupedSectionKeys,
  hasChineseTitle,
} from './compliance-section';

describe('相关合规文件栏目', () => {
  it('按资料语言显示默认标题，手工标题只提示不替换', () => {
    expect(documentTitle('声明与文件', 'en')).toBe('Related compliance documents');
    expect(documentTitle('Related test reports', 'zh-CN')).toBe('相关合规文件');
    expect(documentTitle('Documents 文档', 'en')).toBe('Documents 文档');
    expect(hasChineseTitle('Documents 文档', 'en')).toBe(true);
    expect(hasChineseTitle('文档', 'zh-CN')).toBe(false);
    expect(hasChineseTitle('Documents', 'en')).toBe(false);
  });

  it('采用原来较靠前的位置，排序保存后仍保留两组数据', () => {
    const keys = groupedSectionKeys(['basic', 'reports', 'extra', 'declaration']);
    expect(keys).toEqual(['basic', 'declaration', 'extra']);
    expect(expandSections(keys, complianceKeys)).toEqual([
      'basic', 'declaration', 'reports', 'extra',
    ]);
    expect(groupedSectionKeys(['reports'])).toEqual(['reports']);
  });

  it('调整其他栏目时保留旧版单独隐藏的报告', () => {
    expect(groupedHidden(['reports'], complianceKeys)).toEqual([]);
    expect(expandHidden(['basic'], ['reports'], complianceKeys)).toEqual([
      'basic', 'reports',
    ]);
    expect(expandHidden(['declaration'], [], complianceKeys)).toEqual(complianceKeys);
    expect(expandHidden([], complianceKeys, complianceKeys)).toEqual([]);
  });

  it('只替换原始默认标题', () => {
    expect(complianceTitle('声明与文件', '相关合规文件')).toBe('相关合规文件');
    expect(complianceTitle('下载文件', '相关合规文件')).toBe('下载文件');
  });
});
