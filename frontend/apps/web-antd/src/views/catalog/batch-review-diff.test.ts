import type { ReviewSnapshot } from '#/api/core/batch-reviews';

import { expect, it, vi } from 'vitest';

import { snapshotDiff } from './batch-review-diff';

vi.mock('#/locales', () => ({ $t: (key: string) => key }));

const original: ReviewSnapshot = {
  attachments: [
    {
      available: true,
      description: 'Existing certification',
      display_name: 'Certification',
      file_id: 'original-file',
      file_version_id: 'original-version',
      media_type: 'application/pdf',
      slot_key: 'report',
      version_label: 'V1',
      version_no: 1,
    },
  ],
  basic_info: [],
  brand_revision_id: null,
  brand_theme: {
    logo_file_id: null,
    official_website_url: null,
    primary_color: null,
  },
  draft_version: 2,
  identity: {
    batch_code: 'batch-1',
    brand_name: 'charmast',
    color: 'black',
    manufacture_month: '2026-12-01',
    model: 'model-1',
    usage_class: 'production',
  },
  locale: 'en',
  public_url: null,
  required_languages: ['en'],
  template_revision_id: null,
};

it('显示同名附件替换成另一份同版本号文件的差异', () => {
  const submitted: ReviewSnapshot = {
    ...original,
    attachments: [
      { ...original.attachments[0]!, file_version_id: 'replacement-version' },
    ],
  };
  expect(snapshotDiff(original, submitted)).toEqual([
    expect.objectContaining({
      after: expect.stringContaining('replacement-version'),
      before: expect.stringContaining('original-version'),
      key: 'attachment/report',
    }),
  ]);
});
