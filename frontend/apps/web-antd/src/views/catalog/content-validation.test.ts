import type { BatchAttachment } from '#/api/core/files';
import type { ContentLayout, ProductContent } from '#/api/core/product-content';

import { describe, expect, it } from 'vitest';

import { contentIssue, invalidLink } from './content-validation';

const layout: ContentLayout = {
  identity: [],
  sections: [{
    key: 'reports', number: '12', zh: '报告', en: 'Reports', fields: [],
    groups: [{
      key: 'links', zh: '外部报告', en: 'Links',
      fields: [{ key: 'url', zh: '地址', en: 'URL', kind: 'https' }],
    }],
  }],
};
const content: ProductContent = {
  basic_hidden: [], custom_sections: [], order: ['reports'],
  sections: {
    reports: {
      title: '', visible: true, fields: {}, custom: [],
      groups: { links: [
        { id: 'one', visible: true, values: { url: '' } },
        { id: 'two', visible: true, values: { url: 'http://example.org' } },
      ] },
    },
  },
};

describe('扫码页保存前校验', () => {
  it('允许选填网址留空，拒绝缺少协议或包含账号信息的网址', () => {
    for (const value of ['', ' ', 'https://example.org', ' https://example.org/a '])
      expect(invalidLink(value)).toBe(false);
    for (const value of ['www.example.com', 'https:/invalid', 'http://example.org', 'https://user@example.org'])
      expect(invalidLink(value)).toBe(true);
  });

  it('返回外部报告的准确行号和定位标识', () => {
    expect(contentIssue(layout, content, [])).toMatchObject({
      section: 'reports', field: 'two-url', row: 2,
    });
  });

  it('标记自定义链接和缺少名称的声明附件', () => {
    const draft: ProductContent = { ...content, sections: {}, custom_sections: [
      { id: 'extra', visible: true, title: '说明', fields: [
        { id: 'link', label: '官网', kind: 'https', value: 'example.org', visible: true },
      ] },
    ] };
    expect(contentIssue(layout, draft, [])).toMatchObject({ section: 'extra', field: 'link' });
    const file = { role: 'declaration', display_name: ' ', slot_key: 'doc' } as BatchAttachment;
    expect(contentIssue(layout, { ...draft, custom_sections: [] }, [file])).toMatchObject({
      section: 'declaration', field: 'doc', attachment: true,
    });
  });
});
