import type { ComputedRef } from 'vue';

import type { CatalogPage } from '#/api/core/catalog';

import { computed, reactive, watch } from 'vue';

import { catalogApi } from '#/api/core/catalog';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

import { useCatalogLoad } from './catalog-state';
import { modelLabel } from './model-label';

type Choice = { label: string; value: string };

async function allItems<T>(
  load: (page: number) => Promise<CatalogPage<T>>,
): Promise<T[]> {
  const items: T[] = [];
  for (let page = 1; ; page++) {
    const result = await load(page);
    items.push(...result.items);
    if (!result.items.length || page * result.page_size >= result.total) {
      return items;
    }
  }
}

export function useBatchIntakeChoices(
  brandId: ComputedRef<string | undefined>,
) {
  const models = useCatalogLoad(brandId, (id, signal) =>
    allItems((page) =>
      catalogApi.modelOptions(id, { page, page_size: 100, status: 'active' }, signal),
    ),
  );
  const owners = useCatalogLoad(brandId, (_id, signal) =>
    allItems((page) => catalogApi.owners({ page, page_size: 100 }, signal)),
  );
  const colors = reactive(new Map<string, Choice[]>());
  const loadingColors = reactive(new Set<string>());
  const colorErrors = reactive(new Map<string, string>());
  const modelChoices = computed(() =>
    (models.data.value ?? []).map((item) => ({
      label: `${modelLabel(item.brand_model, item.factory_model)} · ${item.model_key}`,
      value: item.model_key,
    })),
  );
  const ownerChoices = computed(() =>
    (owners.data.value ?? []).map((item) => ({
      label: item.display_name,
      value: item.id,
    })),
  );
  const optionError = computed(() => models.error.value || owners.error.value);
  let controller = new AbortController();

  watch(
    brandId,
    (_id, _previous, onCleanup) => {
      colors.clear();
      colorErrors.clear();
      loadingColors.clear();
      controller = new AbortController();
      const { signal } = controller;
      onCleanup(() => {
        if (!signal.aborted) controller.abort();
      });
    },
    { immediate: true },
  );

  async function loadColors(key: string) {
    const id = brandId.value;
    const model = models.data.value?.find((item) => item.model_key === key);
    if (!id || !model || colors.has(key) || loadingColors.has(key)) return;
    const { signal } = controller;
    loadingColors.add(key);
    colorErrors.delete(key);
    try {
      const variants = await allItems((page) =>
        catalogApi.variantOptions(
          id,
          model.id,
          { page, page_size: 100, status: 'active' },
          signal,
        ),
      );
      if (signal.aborted) return;
      colors.set(
        key,
        variants.map((item) => ({
          label: `${item.color_name} · ${item.color_key}`,
          value: item.color_key,
        })),
      );
    } catch (error) {
      if (!signal.aborted) {
        colorErrors.set(key, getApiMessage(error, $t('catalog.loadFailed')));
      }
    } finally {
      if (!signal.aborted) loadingColors.delete(key);
    }
  }

  function reloadChoices() {
    if (models.error.value) models.reload();
    if (owners.error.value) owners.reload();
  }

  return {
    colorErrors,
    colors,
    loadColors,
    loadingColors,
    modelChoices,
    optionError,
    ownerChoices,
    ownersLoading: owners.loading,
    reloadChoices,
  };
}
