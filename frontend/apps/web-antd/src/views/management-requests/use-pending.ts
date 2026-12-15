import { computed, onActivated, onMounted, onUnmounted, ref } from 'vue';

import { managementRequestsApi } from '#/api/core/management-requests';

import { useCatalogLoad } from '../catalog/catalog-state';

export function usePendingRequests() {
  const ready = ref(true);
  const state = useCatalogLoad(ready, (_, signal) => managementRequestsApi.active(signal));
  const records = computed(() => state.data.value ?? []);
  const targets = computed(() => new Set(records.value.map(item => item.target_id).filter(Boolean)));
  const removing = computed(() => new Set(records.value.filter(item => item.request_type === 'brand_delete').map(item => item.brand_id)));
  function refresh() {
    state.reload();
  }
  onMounted(() => window.addEventListener('focus', refresh));
  onUnmounted(() => window.removeEventListener('focus', refresh));
  onActivated(refresh);
  return { records, refresh, removing, targets };
}
