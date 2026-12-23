import { computed } from 'vue';

import { staffAuthorities } from '#/router/page-access';
import { useAuthStore } from '#/store';

export function useStaffPermissions() {
  const auth = useAuthStore();
  const capabilities = computed(() => new Set(auth.session?.capabilities));
  const authorities = computed(() =>
    auth.session ? staffAuthorities(auth.session) : [],
  );
  const administrator = computed(() => authorities.value.includes('admin'));
  const superAdministrator = computed(() => auth.session?.user.role === 'super_admin');

  function allows(...codes: string[]) {
    return codes.every((code) => capabilities.value.has(code));
  }

  function allowsPage(code: string) {
    return authorities.value.includes(code);
  }

  return { administrator, allows, allowsPage, superAdministrator };
}
