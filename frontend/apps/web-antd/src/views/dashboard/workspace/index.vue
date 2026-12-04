<script lang="ts" setup>
import type { BrandWorkspace } from '#/api/core/brands';

import { computed, ref, shallowRef, watch } from 'vue';
import { useRoute } from 'vue-router';

import { WorkbenchHeader } from '@vben/common-ui';
import { ChevronRight, LayoutGrid, Search } from '@vben/icons';
import { useUserStore } from '@vben/stores';

import { useSessionStorage } from '@vueuse/core';
import {
  Alert,
  Avatar,
  Button,
  Card,
  Descriptions,
  DescriptionsItem,
  Empty,
  Input,
  Menu,
  MenuItem,
  Select,
  Skeleton,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { getBrandsApi } from '#/api/core/brands';
import StaffPage from '#/components/staff-page.vue';
import { $t } from '#/locales';

import BrandProfile from './brand-profile.vue';
import WorkspaceEditor from './workspace-editor.vue';

const userStore = useUserStore();
const route = useRoute();
const requestedBrand = computed(() =>
  route.name === 'BrandManagement' ? route.query.brand : undefined,
);
const userId = computed(() => userStore.userInfo?.userId);
const isAdmin = computed(
  () => userStore.userInfo?.roles?.includes('admin') === true,
);
const savedBrandId = useSessionStorage(
  () => `pbdmps:workspace-brand:${userId.value ?? ''}`,
  '',
  { writeDefaults: false },
);
const brands = shallowRef<BrandWorkspace[]>([]);
const selectedBrandId = ref<string>();
const activeTab = ref('overview');
const search = ref('');
const loading = ref(false);
const failed = ref(false);
const loadRequest = ref(0);

const orderedBrands = computed(() =>
  [...brands.value].sort((a, b) => a.code.localeCompare(b.code)),
);
const selectedBrand = computed(() =>
  brands.value.find((brand) => brand.id === selectedBrandId.value),
);
const visibleBrands = computed(() => {
  const term = search.value.trim().toLowerCase();
  return orderedBrands.value.filter((brand) =>
    brandSearchText(brand).toLowerCase().includes(term),
  );
});
const options = computed(() =>
  orderedBrands.value.map((brand) => ({
    label: brand.internal_name,
    searchText: brandSearchText(brand),
    value: brand.id,
  })),
);

const domainLabels = {
  failed: { color: 'error', key: 'page.brand.domainFailed' },
  pending: { color: 'blue', key: 'page.brand.domainPending' },
  retired: { color: 'default', key: 'page.brand.domainRetired' },
  verified: { color: 'success', key: 'page.brand.domainVerified' },
};
const domainStatus = computed(() => {
  const state = selectedBrand.value?.domain_state;
  return state ? domainLabels[state] : undefined;
});

function brandSearchText(brand: BrandWorkspace) {
  return [
    brand.internal_name,
    brand.code,
    brand.public_name,
    brand.planned_domain,
  ].join(' ');
}

function selectBrand(value: unknown) {
  const id =
    typeof value === 'string' &&
    brands.value.some((brand) => brand.id === value)
      ? value
      : undefined;
  selectedBrandId.value = id;

  if (userId.value) savedBrandId.value = id ?? '';
}

function selectMenuBrand({ key }: { key: unknown }) {
  selectBrand(key);
}

function saveWorkspace(brand: BrandWorkspace, select: boolean) {
  brands.value = brands.value.some((entry) => entry.id === brand.id)
    ? brands.value.map((entry) => (entry.id === brand.id ? brand : entry))
    : [brand, ...brands.value];
  if (select) {
    search.value = '';
    activeTab.value = 'overview';
    selectBrand(brand.id);
  }
}

watch(requestedBrand, (code) => {
  const match = brands.value.find((brand) => brand.code === code);
  if (match) selectBrand(match.id);
});

watch(
  [userId, loadRequest],
  async ([accountId], _previous, onCleanup) => {
    brands.value = [];
    selectedBrandId.value = undefined;
    activeTab.value = 'overview';
    search.value = '';
    failed.value = false;
    loading.value = Boolean(accountId);
    if (!accountId) return;

    const controller = new AbortController();
    onCleanup(() => controller.abort());

    try {
      const collected = new Map<string, BrandWorkspace>();
      for (let page = 1; ; page += 1) {
        const result = await getBrandsApi(page, controller.signal);
        if (controller.signal.aborted || accountId !== userId.value) return;
        for (const brand of result.items) collected.set(brand.id, brand);
        if (
          result.items.length === 0 ||
          page * result.page_size >= result.total
        )
          break;
      }

      brands.value = [...collected.values()];
      const match = orderedBrands.value.find(
        (brand) => brand.code === requestedBrand.value,
      );
      selectBrand(
        match?.id ??
          (collected.has(savedBrandId.value)
            ? savedBrandId.value
            : orderedBrands.value[0]?.id),
      );
    } catch {
      if (!controller.signal.aborted) failed.value = true;
    } finally {
      if (!controller.signal.aborted) loading.value = false;
    }
  },
  { immediate: true },
);
</script>

<template>
  <StaffPage>
    <div>
      <WorkbenchHeader
        class="workspace-heading items-center !border-0 !bg-transparent !p-0 !shadow-none"
      >
        <template #title>{{ $t('page.brand.workspaceTitle') }}</template>
        <template #description>
          {{ $t('page.brand.workspaceDescription') }}
        </template>
        <template #actions>
          <WorkspaceEditor
            v-if="isAdmin && !loading"
            mode="create"
            @saved="saveWorkspace"
          />
        </template>
      </WorkbenchHeader>

      <Card v-if="loading" class="mt-4">
        <Skeleton active :paragraph="{ rows: 5 }" />
      </Card>
      <Alert
        v-else-if="failed"
        class="mt-4"
        :message="$t('page.brand.loadFailed')"
        show-icon
        type="error"
      >
        <template #action>
          <Button size="small" @click="loadRequest += 1">
            {{ $t('page.brand.reload') }}
          </Button>
        </template>
      </Alert>
      <Card v-else-if="!brands.length" class="mt-4">
        <Empty :description="$t('page.brand.noWorkspaces')" />
      </Card>
      <div
        v-else
        class="mt-4 grid items-start gap-4 lg:grid-cols-[16rem_minmax(0,1fr)]"
      >
        <Card
          class="min-w-0"
          :body-style="{ padding: '12px' }"
          size="small"
          :title="$t('page.brand.workspaceList')"
        >
          <template #extra>
            <span class="text-xs tabular-nums text-muted-foreground">
              {{ brands.length }}
            </span>
          </template>
          <label class="sr-only lg:hidden" for="workspace-brand">
            {{ $t('page.brand.workspaceList') }}
          </label>
          <Select
            id="workspace-brand"
            class="w-full lg:!hidden"
            :not-found-content="$t('page.brand.noMatches')"
            option-filter-prop="searchText"
            :options="options"
            :value="selectedBrandId"
            show-search
            @change="selectBrand"
          />
          <div class="hidden lg:block">
            <Input
              v-model:value="search"
              allow-clear
              :aria-label="$t('page.brand.searchWorkspaces')"
              :placeholder="$t('page.brand.searchWorkspaces')"
            >
              <template #prefix>
                <Search
                  aria-hidden="true"
                  class="size-4 text-muted-foreground"
                />
              </template>
            </Input>
            <Menu
              v-if="visibleBrands.length"
              :aria-label="$t('page.brand.workspaceList')"
              class="workspace-menu mt-2 !border-e-0"
              :selected-keys="selectedBrandId ? [selectedBrandId] : []"
              @select="selectMenuBrand"
            >
              <MenuItem v-for="brand in visibleBrands" :key="brand.id">
                <div class="flex h-full min-w-0 items-center gap-2.5">
                  <Avatar
                    aria-hidden="true"
                    class="!shrink-0 !bg-muted !text-muted-foreground"
                    shape="square"
                    :size="32"
                  >
                    {{ brand.code.slice(0, 2).toUpperCase() }}
                  </Avatar>
                  <div class="min-w-0 grow leading-tight">
                    <div
                      class="truncate font-medium"
                      :title="brand.internal_name"
                    >
                      {{ brand.internal_name }}
                    </div>
                    <div
                      class="mt-0.5 truncate text-xs text-muted-foreground"
                      :title="brand.planned_domain ?? brand.code"
                    >
                      {{ brand.planned_domain ?? brand.code }}
                    </div>
                  </div>
                  <ChevronRight
                    v-if="brand.id === selectedBrandId"
                    aria-hidden="true"
                    class="size-4 shrink-0 text-primary"
                  />
                </div>
              </MenuItem>
            </Menu>
            <Empty
              v-else
              class="!mx-0 !my-5"
              :description="$t('page.brand.noMatches')"
              :image="Empty.PRESENTED_IMAGE_SIMPLE"
            />
          </div>
        </Card>

        <Card
          v-if="selectedBrand"
          class="min-w-0 overflow-hidden"
          :body-style="{ padding: 0 }"
        >
          <header
            class="flex items-center gap-3 border-b border-border bg-gradient-to-r from-primary/10 via-card to-card px-4 py-4 sm:gap-4 sm:px-6 sm:py-5"
          >
            <span
              aria-hidden="true"
              class="flex size-11 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary sm:size-12"
            >
              <LayoutGrid class="size-5 sm:size-6" />
            </span>
            <div class="flex min-w-0 flex-wrap items-center gap-2">
              <h2
                class="min-w-0 break-words text-xl font-semibold leading-tight"
              >
                {{ selectedBrand.internal_name }}
              </h2>
              <Tag v-if="selectedBrand.status === 'archived'" class="!m-0">
                {{ $t('page.brand.archived') }}
              </Tag>
            </div>
          </header>

          <Tabs v-model:active-key="activeTab" class="workspace-tabs">
            <TabPane key="overview" :tab="$t('page.brand.overview')">
              <section
                class="flex flex-wrap items-center justify-between gap-2"
              >
                <h3 class="font-semibold">
                  {{ $t('page.brand.workspaceInfo') }}
                </h3>
                <WorkspaceEditor
                  v-if="isAdmin"
                  :brand="selectedBrand"
                  mode="edit"
                  @saved="saveWorkspace"
                />
              </section>
              <Descriptions
                class="mt-4"
                :column="{ xs: 1, sm: 2, md: 2, lg: 2, xl: 2, xxl: 2 }"
                layout="vertical"
                size="small"
              >
                <DescriptionsItem :label="$t('page.brand.code')">
                  <code class="break-all">{{ selectedBrand.code }}</code>
                </DescriptionsItem>
                <DescriptionsItem :label="$t('page.brand.publishedName')">
                  {{
                    selectedBrand.public_name ?? $t('page.brand.notPublished')
                  }}
                </DescriptionsItem>
                <DescriptionsItem :label="$t('page.brand.plannedDomain')">
                  <div
                    v-if="selectedBrand.planned_domain"
                    class="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1"
                  >
                    <span class="break-all">
                      {{ selectedBrand.planned_domain }}
                    </span>
                    <Tag
                      v-if="domainStatus"
                      class="!m-0"
                      :color="domainStatus.color"
                    >
                      {{ $t(domainStatus.key) }}
                    </Tag>
                  </div>
                  <span v-else>{{ $t('page.brand.notConfigured') }}</span>
                </DescriptionsItem>
                <DescriptionsItem
                  v-if="
                    selectedBrand.primary_domain &&
                    selectedBrand.primary_domain !==
                      selectedBrand.planned_domain
                  "
                  :label="$t('page.brand.primaryDomain')"
                >
                  <span class="break-all">{{
                    selectedBrand.primary_domain
                  }}</span>
                </DescriptionsItem>
                <DescriptionsItem :label="$t('page.brand.description')">
                  <span class="whitespace-pre-wrap break-words">
                    {{
                      selectedBrand.description ??
                      $t('page.brand.notConfigured')
                    }}
                  </span>
                </DescriptionsItem>
              </Descriptions>
            </TabPane>
            <TabPane key="profile" :tab="$t('page.brand.profileDraft')">
              <BrandProfile
                :key="selectedBrand.id"
                :brand="selectedBrand"
                :can-edit="isAdmin && selectedBrand.status === 'active'"
              />
            </TabPane>
          </Tabs>
        </Card>
      </div>
    </div>
  </StaffPage>
</template>

<style scoped>
.workspace-heading :deep(div:first-child) {
  margin-inline-start: 0;
}

.workspace-menu :deep(.ant-menu-item) {
  height: 52px;
  margin-inline: 0;
  padding-inline: 8px !important;
  width: 100%;
}

.workspace-tabs :deep(.ant-tabs-nav) {
  margin: 0;
  padding-inline: clamp(16px, 2vw, 24px);
}

.workspace-tabs :deep(.ant-tabs-content-holder) {
  padding: clamp(16px, 2vw, 24px);
}
</style>
