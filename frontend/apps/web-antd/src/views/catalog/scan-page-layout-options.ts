import type { ScanLayoutItem } from './scan-layout-order';

import type { ScanLayoutSample } from '#/api/core/brand-page-template';
import type { ContentLayout, CustomValue } from '#/api/core/product-content';

import { contentImageSections } from '#/api/core/product-content';
import { $t } from '#/locales';

import { basicFields } from './catalog-state';
import {
  belongsToContentRole,
  contentAttachmentRole,
} from './content-attachment-role';
import { QR_HIDDEN_IDENTITY } from './qr-page-arrangement';
import { orderedLayoutItems } from './scan-layout-order';

export interface ScanPageLayoutSection extends ScanLayoutItem {
  attachments: ScanLayoutItem[];
  fields: ScanLayoutItem[];
  groups: { key: string; label: string; rows: ScanLayoutItem[] }[];
  images?: ScanLayoutItem[];
  number?: string;
  originalLabel?: string;
  summaryIdentity?: ScanLayoutItem[];
  summaryMetadata?: ScanLayoutItem[];
}

const specificationFields = [
  'approximate_weight',
  'rated_capacity',
  'nominal_energy',
  'rated_voltage',
] as const;

export function scanPageSections(
  layout: ContentLayout | undefined,
  locale: string,
  sample?: ScanLayoutSample,
  mode?: 'brand' | 'qr',
): ScanPageLayoutSection[] {
  const content = sample?.content;
  const boundSlots = contentImageSections(content);
  const imagesFor = (section: string) =>
    (sample?.attachments ?? [])
      .filter((file) => boundSlots.get(file.slot_key) === section)
      .map((file, index) => ({
        key: file.slot_key,
        label:
          file.display_name ||
          $t('scan-template.unnamedFile', { index: index + 1 }),
      }));
  const label = (item: { en: string; zh: string }) =>
    locale === 'zh-CN' ? item.zh : item.en;
  const customFields = (items: CustomValue[] = []) =>
    items.map((item, index) => ({
      key: item.id,
      label:
        item.label.trim() ||
        $t('scan-template.unnamedField', { index: index + 1 }),
    }));
  const customGroups = (scope: string, items: CustomValue[] = []) =>
    items.flatMap((item) => {
      if (typeof item.value !== 'object') return [];
      const rows =
        'items' in item.value
          ? item.value.items.map((row) => ({ key: row.id, label: row.value }))
          : 'rows' in item.value
            ? item.value.rows.map((row) => ({
                key: row.id,
                label: Object.values(row.values).filter(Boolean).join(' · '),
              }))
            : [];
      return rows.length
        ? [
            {
              key: `${scope}.${item.id}`,
              label: item.label || $t('content-editor.customFields'),
              rows: rows.map((row, index) => ({
                ...row,
                label:
                  row.label.trim().slice(0, 120) ||
                  $t('scan-template.unnamedRow', { index: index + 1 }),
              })),
            },
          ]
        : [];
    });
  const sections: ScanPageLayoutSection[] = (layout?.sections ?? [])
    .filter(
      ({ key, number }) =>
        (number || key === 'summary') &&
        (mode === 'brand' || !content?.removed_sections?.includes(key)),
    )
    .map((section) => {
      const source = content?.sections?.[section.key];
      const definitions =
        section.key === 'basic'
          ? [...(layout?.identity ?? []), ...section.fields]
          : section.fields;
      const fields = definitions
        .filter(
          ({ key }) =>
            (section.key !== 'summary' || key !== 'page_title') &&
            (mode !== 'qr' ||
              section.key !== 'basic' ||
              !QR_HIDDEN_IDENTITY.includes(key)),
        )
        .map((item) => ({ key: item.key, label: label(item) }));
      const shared =
        section.key === 'basic'
          ? basicFields
          : section.key === 'specifications'
            ? specificationFields
            : [];
      fields.unshift(
        ...shared.map((key) => ({ key, label: $t(`catalog.${key}`) })),
      );
      fields.push(...customFields(source?.custom));
      if (section.key === 'summary') {
        fields.push(
          ...['battery_category', 'chemistry', 'product_name'].map((key) => ({
            key,
            label: $t(`catalog.${key}`),
          })),
          {
            key: 'manufacturer_name',
            label: $t('scan-template.summaryManufacturer'),
          },
        );
        const introOrder = [
          'regulation',
          'battery_category',
          'chemistry',
          'heading',
          'product_name',
          'subtitle',
          'manufacturer_name',
        ];
        fields.splice(
          0,
          fields.length,
          ...orderedLayoutItems(fields, introOrder),
        );
      }
      const role = contentAttachmentRole[section.key];
      const attachments = role
        ? (sample?.attachments ?? []).filter(
            (item) =>
              !boundSlots.has(item.slot_key) &&
              belongsToContentRole(item, role),
          )
        : [];
      return {
        attachments: attachments.map((file, index) => ({
          key: file.slot_key,
          label:
            file.display_name ||
            $t('scan-template.unnamedFile', { index: index + 1 }),
        })),
        fields,
        groups: [
          ...section.groups.map((group) => ({
            key: `${section.key}.${group.key}`,
            label: label(group),
            rows: (source?.groups?.[group.key] ?? []).map((row, index) => ({
              key: row.id,
              label:
                group.fields
                  .map((field) => row.values[field.key]?.trim())
                  .filter(Boolean)
                  .join(' · ')
                  .slice(0, 120) ||
                $t('scan-template.unnamedRow', { index: index + 1 }),
            })),
          })),
          ...customGroups(section.key, source?.custom),
        ],
        key: section.key,
        images: imagesFor(section.key),
        label: source?.title?.trim() || label(section),
        number: section.number,
        originalLabel: label(section),
        summaryMetadata:
          section.key === 'summary'
            ? definitions
                .filter(({ key }) => key === 'page_title')
                .map((item) => ({ key: item.key, label: label(item) }))
            : undefined,
        summaryIdentity:
          section.key === 'summary'
            ? (layout?.identity ?? [])
                .filter(
                  ({ key }) =>
                    key === 'model' ||
                    (mode !== 'qr' && QR_HIDDEN_IDENTITY.includes(key)),
                )
                .map((item) => ({ key: item.key, label: label(item) }))
            : undefined,
      };
    });
  for (const [index, section] of (content?.custom_sections ?? []).entries()) {
    sections.push({
      attachments: [],
      fields: customFields(section.fields),
      groups: customGroups(section.id, section.fields),
      images: imagesFor(section.id),
      key: section.id,
      label:
        section.title.trim() ||
        $t('scan-template.unnamedSection', { index: index + 1 }),
    });
  }
  return orderedLayoutItems(
    sections,
    mode === 'qr' ? ['summary', ...(content?.order ?? [])] : content?.order,
  );
}
