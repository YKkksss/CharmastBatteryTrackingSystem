<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';

import { computed, shallowRef, useTemplateRef } from 'vue';
import { RouterLink, useRoute } from 'vue-router';

import { ArrowLeft, RotateCw, Save } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import { Alert, Button, Card, message, Skeleton } from 'ant-design-vue';

import { getBrandApi } from '#/api/core/brands';
import StaffPage from '#/components/staff-page.vue';
import { $t } from '#/locales';
import { useStaffPermissions } from '#/composables/use-staff-permissions';

import { paramText, useCatalogLoad } from '../../catalog/catalog-state';
import BrandProfile from './brand-profile.vue';

const route = useRoute();
const user = useUserStore();
const profile = useTemplateRef('profile');
const savedBrand = shallowRef<BrandWorkspace>();
const target = computed(() => {
  const id = paramText(route.params.brandId);
  return id && user.userInfo?.userId
    ? ([user.userInfo.userId, id] as const)
    : undefined;
});
const {
  data: brand,
  error,
  loading,
  reload,
} = useCatalogLoad(target, ([, id], signal) => getBrandApi(id, signal));
const canEdit = computed(
  () => brand.value?.status === 'active' && allows('brand.draft.edit'),
);
const { administrator, allows } = useStaffPermissions();
const back = computed(() => ({
  name: 'BrandManagement',
  query: { brand: brand.value?.code },
}));
const titleBrand = computed(() =>
  savedBrand.value?.id === brand.value?.id ? savedBrand.value : brand.value,
);

function onSaved(updated: BrandWorkspace) {
  savedBrand.value = updated;
  message.success($t('page.brand.saved'));
  void profile.value?.reload();
}
</script>

<template>
  <StaffPage>
    <RouterLink
      :to="back"
      class="mb-4 inline-flex items-center gap-2 text-sm text-primary hover:underline"
    >
      <ArrowLeft class="size-4" aria-hidden="true" />
      {{ $t('page.brand.backToBrands') }}
    </RouterLink>
    <h1 class="pb-5 text-[26px] font-semibold leading-tight">
      {{
        titleBrand
          ? `${titleBrand.internal_name} · ${$t('page.brand.details')}`
          : $t('page.brand.details')
      }}
    </h1>
    <Alert v-if="error" :message="error" show-icon type="error">
      <template #action>
        <Button size="small" @click="reload"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('page.brand.reload') }}</Button
        >
      </template>
    </Alert>
    <Card v-else>
      <Skeleton v-if="loading" active :paragraph="{ rows: 4 }" />
      <BrandProfile
        v-else-if="brand"
        :key="brand.id"
        ref="profile"
        :brand="brand"
        :can-edit="canEdit"
        :can-manage="administrator"
        @saved="onSaved"
      />
      <div v-if="profile?.canEdit" class="mt-4 flex justify-end">
        <Button
          type="primary"
          :disabled="!profile.canSave"
          :loading="profile.saving"
          @click="profile.save()"
          ><template #icon><Save aria-hidden="true" class="size-4" /></template>
          {{ $t('page.brand.save') }}
        </Button>
      </div>
    </Card>
  </StaffPage>
</template>
