<script lang="ts" setup>
import { computed } from 'vue';
import { RouterLink, useRoute } from 'vue-router';

import { ArrowLeft } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import { Alert, Button, Card, Skeleton } from 'ant-design-vue';

import { getBrandApi } from '#/api/core/brands';
import StaffPage from '#/components/staff-page.vue';
import { $t } from '#/locales';

import { paramText, useCatalogLoad } from '../../catalog/catalog-state';
import BrandProfile from './brand-profile.vue';

const route = useRoute();
const user = useUserStore();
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
  () =>
    brand.value?.status === 'active' &&
    user.userInfo?.roles?.includes('admin') === true,
);
const back = computed(() => ({
  name: 'BrandManagement',
  query: { brand: brand.value?.code },
}));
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
        brand
          ? `${brand.internal_name} · ${$t('page.brand.profileDraft')}`
          : $t('page.brand.profileDraft')
      }}
    </h1>
    <Alert v-if="error" :message="error" show-icon type="error">
      <template #action>
        <Button size="small" @click="reload">{{
          $t('page.brand.reload')
        }}</Button>
      </template>
    </Alert>
    <Card v-else>
      <Skeleton v-if="loading" active :paragraph="{ rows: 4 }" />
      <BrandProfile
        v-else-if="brand"
        :key="brand.id"
        :brand="brand"
        :can-edit="canEdit"
      />
    </Card>
  </StaffPage>
</template>
