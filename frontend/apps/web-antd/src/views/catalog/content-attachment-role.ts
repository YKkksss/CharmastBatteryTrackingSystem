import type {
  AuthorizedFileVersion,
  BatchAttachment,
  LibraryFile,
} from '#/api/core/files';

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
  item: Pick<BatchAttachment, 'role'>,
  role: ContentAttachmentRole,
) {
  return role === 'report'
    ? !item.role || ['attachment', 'report', 'manual'].includes(item.role)
    : item.role === role;
}

export function attachmentFromLibrary(
  file: LibraryFile,
  version: AuthorizedFileVersion,
  role: ContentAttachmentRole,
  previous?: BatchAttachment,
): BatchAttachment {
  return {
    available: true,
    role,
    category_name: file.category_name,
    description: previous?.description ?? '',
    display_name: previous?.display_name ?? file.display_name,
    file_id: file.id,
    file_version_id: version.id,
    grant_id: version.grant_id,
    media_type: version.media_type,
    original_filename: version.original_filename,
    slot_key: previous?.slot_key ?? crypto.randomUUID(),
    version_label: version.version_label,
    version_no: version.version_no,
    visible: previous?.visible ?? true,
  };
}
