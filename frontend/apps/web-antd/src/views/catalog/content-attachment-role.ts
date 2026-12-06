import type { BatchAttachment } from '#/api/core/files';

export type ContentAttachmentRole =
  | 'declaration'
  | 'product_image'
  | 'report'
  | 'symbol';

export const contentAttachmentRole: Record<
  string,
  ContentAttachmentRole | undefined
> = {
  declaration: 'declaration',
  reports: 'report',
  specifications: 'product_image',
  waste: 'symbol',
};

export function belongsToContentRole(
  item: BatchAttachment,
  role: ContentAttachmentRole,
) {
  return role === 'report'
    ? !item.role || ['attachment', 'report', 'manual'].includes(item.role)
    : item.role === role;
}
