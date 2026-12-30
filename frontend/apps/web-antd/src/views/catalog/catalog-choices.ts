import type { CatalogBatch, CatalogDraftSource } from '#/api/core/catalog';

import { catalogApi } from '#/api/core/catalog';
import { $t } from '#/locales';

import { modelLabel } from './model-label';

export function describeDraftSource(source: CatalogDraftSource) {
  return $t('catalog.sourceVersion', {
    source: $t(`catalog.sourceKinds.${source.kind}`),
    version: source.version,
  });
}

export async function modelOptions(
  brand: string,
  search: string,
  signal: AbortSignal,
) {
  const result = await catalogApi.modelOptions(
    brand,
    { q: search || undefined, page: 1, page_size: 50, status: 'active' },
    signal,
  );
  return result.items.map((item) => ({
    label: modelLabel(item.brand_model, item.factory_model),
    value: item.id,
  }));
}

export async function variantOptions(
  brand: string,
  model: string,
  search: string,
  signal: AbortSignal,
) {
  const result = await catalogApi.variantOptions(
    brand,
    model,
    { q: search || undefined, page: 1, page_size: 50, status: 'active' },
    signal,
  );
  return result.items.map((item) => ({
    label: item.color_name,
    value: item.id,
  }));
}

export async function ownerOptions(search: string, signal: AbortSignal) {
  const result = await catalogApi.owners(
    { q: search || undefined, page: 1, page_size: 50 },
    signal,
  );
  return result.items.map((item) => ({
    label: item.display_name,
    value: item.id,
  }));
}

export function draftStates() {
  return [
    { color: 'orange', label: $t('catalog.draft'), value: 'draft' },
    { color: 'gold', label: $t('catalog.pending'), value: 'pending_review' },
    { color: 'red', label: $t('catalog.rejected'), value: 'returned' },
  ] satisfies {
    color: string;
    label: string;
    value: CatalogBatch['draft_state'];
  }[];
}

export function publicationStates() {
  return [
    { color: 'orange', label: $t('catalog.unpublished'), value: 'unpublished' },
    { color: 'blue', label: $t('catalog.publishing'), value: 'publishing' },
    { color: 'green', label: $t('catalog.published'), value: 'effective' },
    { color: 'red', label: $t('catalog.publicationFailed'), value: 'failed' },
    { color: 'default', label: $t('catalog.withdrawn'), value: 'withdrawn' },
  ] satisfies {
    color: string;
    label: string;
    value: CatalogBatch['published_state'];
  }[];
}
