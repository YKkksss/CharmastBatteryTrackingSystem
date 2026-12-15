import type { BatchAttachment } from '#/api/core/files';
import type { ContentLayout, CustomValue, ProductContent } from '#/api/core/product-content';

import { externalFileUrl } from '#/api/core/files';

import { belongsToContentRole, contentAttachmentRole } from './content-attachment-role';

export function invalidLink(value?: string) {
  const text = value?.trim();
  return !!text && (!/^https:\/\/[^/\s]/i.test(text) || /[\s\\]/.test(text) || !externalFileUrl(text));
}

export function contentIssue(
  layout: ContentLayout,
  content: ProductContent,
  attachments: BatchAttachment[],
) {
  const customLink = (fields: CustomValue[]) =>
    fields.find(({ kind, value }) =>
      kind === 'https' && typeof value === 'string' && invalidLink(value),
    );
  for (const section of layout.sections) {
    const current = content.sections[section.key];
    if (!current) continue;
    for (const field of section.fields) {
      if (field.kind === 'https' && invalidLink(current.fields[field.key]?.value))
        return { section: section.key, field: field.key, label: field };
    }
    for (const group of section.groups) {
      for (const [index, row] of (current.groups[group.key] ?? []).entries()) {
        const field = group.fields.find(
          (entry) => entry.kind === 'https' && invalidLink(row.values[entry.key]),
        );
        if (field)
          return { section: section.key, field: row.id + '-' + field.key, label: field, row: index + 1 };
      }
    }
    const custom = customLink(current.custom);
    if (custom) return { section: section.key, field: custom.id, name: custom.label };
  }
  for (const section of content.custom_sections) {
    const custom = customLink(section.fields);
    if (custom) return { section: section.id, field: custom.id, name: custom.label };
  }
  const file = attachments.find((item) => !item.display_name.trim());
  if (file) {
    const section = Object.entries(contentAttachmentRole).find(
      ([, role]) => role && belongsToContentRole(file, role),
    )?.[0];
    if (section) return { section, field: file.slot_key, attachment: true };
  }
}
