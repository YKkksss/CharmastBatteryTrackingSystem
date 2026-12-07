import { computed } from 'vue';

import { useAuthStore } from '#/store';

export function useStaffPermissions() {
  const auth = useAuthStore();
  const administrator = computed(() => auth.session?.user.role === 'admin');
  const capabilities = computed(() => new Set(auth.session?.capabilities));

  function allows(...codes: string[]) {
    return codes.every((code) => capabilities.value.has(code));
  }

  return { administrator, allows };
}
