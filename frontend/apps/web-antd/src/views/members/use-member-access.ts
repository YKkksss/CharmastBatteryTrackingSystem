import type { AssignableRole, MemberRole, TeamMember } from '#/api/core/members';

import { computed } from 'vue';

import { $t } from '#/locales';
import { useAuthStore } from '#/store';

export function useMemberAccess() {
  const auth = useAuthStore();
  const roles = computed<AssignableRole[]>(() => {
    switch (auth.session?.user.role) {
      case 'super_admin':
        return ['editor', 'admin'];
      case 'admin':
        return ['editor'];
      default:
        return [];
    }
  });
  const roleOptions = computed(() =>
    roles.value.map((value) => ({ label: $t(`members.role.${value}`), value })),
  );

  function canAssign(role: MemberRole): role is AssignableRole {
    return roles.value.some((allowed) => role === allowed);
  }

  function canManageMember(member: Pick<TeamMember, 'id' | 'role'>) {
    return member.id !== auth.session?.user.id && canAssign(member.role);
  }

  function canTransferTo(member: Pick<TeamMember, 'id' | 'role' | 'status'>) {
    return auth.session?.user.role === 'super_admin' &&
      member.id !== auth.session.user.id &&
      member.role === 'admin' && member.status === 'active';
  }

  return { canAssign, canManageMember, canTransferTo, roleOptions };
}
