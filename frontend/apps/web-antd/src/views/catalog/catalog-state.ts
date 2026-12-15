import type {
  LocationQueryRaw,
  RouteLocationNormalizedLoaded,
} from 'vue-router';
import type { Ref } from 'vue';

import {
  computed,
  onActivated,
  onDeactivated,
  onScopeDispose,
  ref,
  shallowRef,
  watch,
} from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useUserStore } from '@vben/stores';

import { useDebounceFn, useSessionStorage } from '@vueuse/core';
import dayjs from 'dayjs';

import { getBrandOptionsApi } from '#/api/core/brands';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

export function useTableSearch(search: () => void) {
  const schedule = useDebounceFn(search, 1000);
  onDeactivated(schedule.cancel);
  onScopeDispose(schedule.cancel);

  function apply() {
    schedule.cancel();
    search();
  }

  return { apply, schedule };
}

export function useCatalogLoad<Key, Data>(
  key: Readonly<Ref<Key | undefined>>,
  load: (key: Key, signal: AbortSignal) => Promise<Data>,
) {
  const data = shallowRef<Data>();
  const error = ref('');
  const loading = ref(false);
  const refresh = ref(0);
  let active = true;
  let pending: AbortController | undefined;
  let resume = false;
  onDeactivated(() => {
    active = false;
    if (pending) {
      resume = true;
      pending.abort();
      loading.value = false;
    }
  });
  onActivated(() => {
    active = true;
    if (resume) {
      resume = false;
      refresh.value++;
    }
  });

  watch(
    [key, refresh],
    async ([value], previous, onCleanup) => {
      if (!active) {
        resume = true;
        return;
      }
      if (previous?.[0] !== value) data.value = undefined;
      error.value = '';
      loading.value = value !== undefined;
      if (value === undefined) return;
      const controller = new AbortController();
      pending = controller;
      onCleanup(() => controller.abort());
      try {
        const result = await load(value, controller.signal);
        if (!controller.signal.aborted) data.value = result;
      } catch (reason) {
        if (!controller.signal.aborted) {
          error.value = getApiMessage(reason, $t('catalog.loadFailed'));
        }
      } finally {
        if (pending === controller) pending = undefined;
        if (!controller.signal.aborted) loading.value = false;
      }
    },
    { immediate: true },
  );

  return { data, error, loading, reload: () => refresh.value++ };
}

export function useCatalogBrand(
  section:
    | 'CatalogAnalytics'
    | 'CatalogBatches'
    | 'CatalogLinks'
    | 'CatalogModels',
  { allowAllBrands = false, preferSavedBrand = false } = {},
) {
  const route = useRoute();
  const router = useRouter();
  const entryName = `${section}Home`;
  const isEntryPage = !allowAllBrands && route.name === entryName;
  const navigationError = ref('');
  const userStore = useUserStore();
  const accountId = computed(() => userStore.userInfo?.userId);
  const selection = useSessionStorage(
    () => `pbdmps:workspace-brand:${accountId.value ?? ''}`,
    '',
    { writeDefaults: false },
  );
  const result = useCatalogLoad(accountId, async (_account, signal) => {
    const brands = [];
    for (let page = 1; ; page += 1) {
      const data = await getBrandOptionsApi(page, signal);
      brands.push(...data.items);
      if (data.items.length === 0 || page * data.page_size >= data.total) break;
    }
    return brands.sort((a, b) => a.code.localeCompare(b.code));
  });
  const routeBrand = computed(() =>
    paramText(allowAllBrands ? route.query.brand : route.params.brandKey),
  );
  const resolvedBrand = computed(() => {
    if (routeBrand.value) {
      return result.data.value?.find(
        (item) =>
          item.code === routeBrand.value || item.id === routeBrand.value,
      );
    }
    if (allowAllBrands) {
      return preferSavedBrand
        ? result.data.value?.find((item) => item.id === selection.value)
        : undefined;
    }
    return (
      result.data.value?.find((item) => item.id === selection.value) ??
      result.data.value?.find((item) => item.status === 'active') ??
      result.data.value?.[0]
    );
  });
  const brand = computed(() => (isEntryPage ? undefined : resolvedBrand.value));
  const brandOptions = computed(() =>
    isEntryPage
      ? []
      : (result.data.value ?? []).map((item) => ({
          label: item.internal_name,
          value: item.id,
        })),
  );
  const modelCreationBrandOptions = computed(() =>
    (result.data.value ?? []).map((item) => ({
      disabled: item.status !== 'active',
      label: item.internal_name,
      value: item.id,
    })),
  );
  const brandError = computed(() => {
    if (navigationError.value) return navigationError.value;
    if (result.error.value) return result.error.value;
    if (
      !allowAllBrands &&
      !result.loading.value &&
      result.data.value &&
      !resolvedBrand.value
    ) {
      return $t(
        routeBrand.value ? 'catalog.brandMissing' : 'page.brand.noWorkspaces',
      );
    }
    return '';
  });
  const brandLoading = computed(
    () =>
      result.loading.value ||
      (isEntryPage && Boolean(resolvedBrand.value) && !brandError.value),
  );

  watch(
    resolvedBrand,
    async (current) => {
      if (!current) return;
      if (accountId.value) selection.value = current.id;
      if (!isEntryPage || route.name !== entryName) return;

      try {
        const failure = await router.replace({
          name: section,
          params: { brandKey: current.code },
          query: route.query,
          hash: route.hash,
        });
        if (failure && route.name === entryName) {
          navigationError.value = $t('catalog.loadFailed');
        }
      } catch (reason) {
        navigationError.value = getApiMessage(reason, $t('catalog.loadFailed'));
      }
    },
    { immediate: true },
  );

  function chooseBrand(id: string) {
    const next = result.data.value?.find((item) => item.id === id);
    if (next && next.id !== brand.value?.id) {
      void router.push({ name: section, params: { brandKey: next.code } });
    }
  }

  return {
    brand,
    brandError,
    brandLoading,
    brandOptions,
    brands: result.data,
    chooseBrand,
    modelCreationBrandOptions,
    reloadBrands: () => {
      navigationError.value = '';
      result.reload();
    },
  };
}

export const pageSizes = [10, 20, 50, 100];

export function paramText(value: unknown) {
  return typeof value === 'string' ? value : '';
}

export function batchListBackLocation(route: RouteLocationNormalizedLoaded) {
  return {
    name: 'CatalogBatchesHome',
    query: {
      ...route.query,
      brand: paramText(route.query.brand ?? route.params.brandKey) || undefined,
      edit: undefined,
    },
  };
}

export function pageIn(value: unknown) {
  const page = Number(paramText(value));
  return Number.isSafeInteger(page) && page > 0 && page <= 100_000 ? page : 1;
}

export function pageSizeIn(value: unknown) {
  const size = Number(paramText(value));
  return pageSizes.includes(size) ? size : 20;
}

export function queryValues<T extends Record<string, unknown>>(values: T) {
  const query: LocationQueryRaw = {};
  for (const [key, value] of Object.entries(values)) {
    if (typeof value === 'string' && value) query[key] = value;
    if (typeof value === 'number') query[key] = String(value);
    if (value === true) query[key] = 'true';
  }
  return query;
}

export function displayTime(value: string) {
  const date = dayjs(value);
  return date.isValid() ? date.format('YYYY-MM-DD HH:mm') : '—';
}

export const basicFields = [
  'product_name',
  'battery_category',
  'chemistry',
  'rated_voltage',
  'rated_capacity',
  'nominal_energy',
  'approximate_weight',
  'manufacture_location',
  'country_of_origin',
] as const;
