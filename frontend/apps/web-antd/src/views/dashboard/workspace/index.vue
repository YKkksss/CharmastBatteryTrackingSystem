<script lang="ts" setup>
import type { ManagementRequestType } from '#/api/core/management-requests';
import type { BrandWorkspace } from '#/api/core/brands';

import {
  computed,
  h,
  nextTick,
  ref,
  shallowRef,
  useTemplateRef,
  watch,
} from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useVbenModal } from '@vben/common-ui';
import {
  Building2,
  Link2,
  Plus,
  RotateCw,
  Search,
  SquarePen,
  Trash2,
  X,
} from '@vben/icons';
import { useUserStore } from '@vben/stores';

import { useSessionStorage } from '@vueuse/core';
import {
  Alert,
  Avatar,
  Button,
  Card,
  Empty,
  Input,
  message,
  Modal,
  Skeleton,
  Tag,
} from 'ant-design-vue';

import { brandLogoUrl, deleteBrandApi, getBrandApi, getBrandsApi } from '#/api/core/brands';
import { usePendingRequests } from '../../management-requests/use-pending';
import RequestDialog from '../../management-requests/create-dialog.vue';
import { sitesApi } from '#/api/core/sites';
import { getApiMessage, getHttpStatus } from '#/api/request';
import StaffPage from '#/components/staff-page.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { useStaffPermissions } from '#/composables/use-staff-permissions';
import { $t } from '#/locales';

import { displayTime } from '../../catalog/catalog-state';
import DomainOverview from '../../sites/index.vue';
import BrandEditDrawer from './brand-edit-drawer.vue';
import BrandProfile from './brand-profile.vue';

const userStore = useUserStore();
const { allows, allowsPage } = useStaffPermissions();
const showOverview = ref(false);
const route = useRoute();
const router = useRouter();
const requestedBrand = computed(() =>
  route.name === 'BrandManagement' ? route.query.brand : undefined,
);
const requestedTemplate = computed(() =>
  route.name === 'BrandManagement' ? route.query.template : undefined,
);
const userId = computed(() => userStore.userInfo?.userId);
const request = shallowRef<{ type: ManagementRequestType; brand?: BrandWorkspace }>();
const active = usePendingRequests();
const pending = computed(() => new Map(active.records.value.filter(row => row.request_type.startsWith('brand_')).map(row => [row.brand_id, row])));
function requested() {
  request.value = undefined;
  active.refresh();
  message.success($t('management-requests.sent'));
}
const isAdmin = computed(
  () => userStore.userInfo?.roles?.includes('admin') === true,
);
const savedBrandId = useSessionStorage(
  () => `pbdmps:workspace-brand:${userId.value ?? ''}`,
  '',
  { writeDefaults: false },
);
const profile = useTemplateRef('profile');
const editDrawer = useTemplateRef('editDrawer');
const creatingBrand = ref(false);
const deleteTarget = shallowRef<BrandWorkspace>();
const deleting = ref(false);
const deleteError = ref('');
const brands = shallowRef<BrandWorkspace[]>([]);
const search = ref('');
const loading = ref(false);
const failed = ref(false);
const loadRequest = ref(0);
let profileTrigger: HTMLElement | undefined;

const [ProfileModal, profileModalApi] = useVbenModal({
  onBeforeClose: () => !profile.value?.saving,
  onClickOutside: () => dismissProfile(),
  onConfirm: () => profile.value?.save(),
  onOpened: () => profile.value?.focusForm(),
  onClosed() {
    creatingBrand.value = false;
    if (profileTrigger?.isConnected && profileTrigger.getClientRects().length) {
      profileTrigger.focus({ preventScroll: true });
    }
    profileTrigger = undefined;
  },
});
const dismissProfile = useDialogDismiss({
  isDirty: () => profile.value?.isDirty === true,
  isBusy: () => profile.value?.isBusy === true,
  close: () => profileModalApi.close(),
});

const orderedBrands = computed(() =>
  [...brands.value].sort((a, b) => a.code.localeCompare(b.code)),
);
const visibleBrands = computed(() => {
  const term = search.value.trim().toLowerCase();
  return orderedBrands.value.filter((brand) =>
    [
      brand.internal_name,
      brand.code,
      brand.public_name,
      brand.planned_domain,
      brand.primary_domain,
    ]
      .join(' ')
      .toLowerCase()
      .includes(term),
  );
});

const domainLabels = {
  failed: { color: 'error', key: 'page.brand.domainFailed' },
  pending: { color: 'blue', key: 'page.brand.domainPending' },
  retired: { color: 'default', key: 'page.brand.domainRetired' },
  verified: { color: 'success', key: 'page.brand.domainVerified' },
};

function selectBrand(brand: BrandWorkspace) {
  if (userId.value) savedBrandId.value = brand.id;
}

function syncSavedBrand() {
  if (!userId.value || brands.value.some(({ id }) => id === savedBrandId.value))
    return;
  const fallback =
    orderedBrands.value.find(({ status }) => status === 'active') ??
    orderedBrands.value[0];
  savedBrandId.value = fallback?.id ?? '';
}

function openCreate(event: MouseEvent) {
  if (!isAdmin.value) {
    request.value = { type: 'brand_create' };
    return;
  }
  profileTrigger =
    event.currentTarget instanceof HTMLElement
      ? event.currentTarget
      : undefined;
  creatingBrand.value = true;
  profileModalApi.open();
}

function openEdit(event: MouseEvent, brand: BrandWorkspace) {
  selectBrand(brand);
  const opener = event.currentTarget;
  editDrawer.value?.open(
    brand,
    opener instanceof HTMLElement ? opener : undefined,
  );
}

function openDelete(brand: BrandWorkspace) {
  if (!isAdmin.value) {
    request.value = { type: 'brand_delete', brand };
    return;
  }
  deleteError.value = '';
  deleteTarget.value = brand;
}

function openSites(key: string, domainId?: string, seo = false) {
  const brand = brands.value.find((entry) => entry.id === key || entry.code === key);
  if (!brand) {
    message.error($t('sites.notFound'));
    return;
  }
  showOverview.value = false;
  void focusBrand(brand);
  editDrawer.value?.open(brand, undefined, 'sites', { domainId, seo });
}

async function refreshDomain(id: string) {
  const previous = brands.value.find((brand) => brand.id === id);
  if (!previous) return;
  try {
    const updated = await getBrandApi(id);
    brands.value = brands.value.map((brand) => brand === previous ? updated : brand);
  } catch {
    message.error($t('page.brand.loadFailed'));
  }
}

function cancelDelete() {
  if (!deleting.value) deleteTarget.value = undefined;
}

async function confirmDelete() {
  const brand = deleteTarget.value;
  const account = userId.value;
  if (!brand || !account || !isAdmin.value || deleting.value) return;
  deleteError.value = '';
  deleting.value = true;
  try {
    await deleteBrandApi(brand.id, brand.version);
    if (userId.value !== account) return;
    brands.value = brands.value.filter(({ id }) => id !== brand.id);
    syncSavedBrand();
    deleteTarget.value = undefined;
    message.success($t('page.brand.deleted'));
  } catch (error) {
    if (userId.value !== account) return;
    const status = getHttpStatus(error);
    if (status === 404 || status === 412) {
      deleteTarget.value = undefined;
      loadRequest.value += 1;
    } else {
      deleteError.value = getApiMessage(error, $t('page.brand.deleteFailed'));
    }
  } finally {
    deleting.value = false;
  }
}

async function focusBrand(brand: BrandWorkspace) {
  selectBrand(brand);
  search.value = '';
  await nextTick();
  document
    .getElementById(`brand-card-${brand.id}`)
    ?.scrollIntoView({ block: 'nearest' });
}

function saveWorkspace(brand: BrandWorkspace) {
  brands.value = brands.value.some((entry) => entry.id === brand.id)
    ? brands.value.map((entry) => (entry.id === brand.id ? brand : entry))
    : [...brands.value, brand];
  message.success($t('page.brand.saved'));
}

function onBrandCreated(brand: BrandWorkspace) {
  saveWorkspace(brand);
  void focusBrand(brand);
  void profileModalApi.close();
}

watch(requestedBrand, (code) => {
  const match = brands.value.find((brand) => brand.code === code);
  if (match) void focusBrand(match);
});

watch(
  [() => route.fullPath, loading],
  async (_, _previous, onCleanup) => {
    if (route.name !== 'BrandManagement' || loading.value || failed.value || !allowsPage('page.sites')) return;
    const { domain, seo, sites, ...query } = route.query;
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    try {
      if (typeof domain === 'string' && domain) {
        const site = await sitesApi.read(domain, controller.signal);
        if (controller.signal.aborted) return;
        openSites(site.brand_id, site.id);
      } else if (typeof seo === 'string' && seo) {
        openSites(seo, undefined, true);
      } else if (sites === 'overview') {
        showOverview.value = true;
      } else return;
    } catch (reason) {
      if (controller.signal.aborted) return;
      message.error(getApiMessage(reason, $t('sites.notFound')));
      showOverview.value = true;
    }
    void router.replace({ query });
  },
);

watch([requestedTemplate, loading], ([id, isLoading]) => {
  if (typeof id !== 'string' || isLoading) return;
  const brand = brands.value.find((entry) => entry.id === id);
  if (!brand) return;
  void focusBrand(brand);
  editDrawer.value?.open(brand, undefined, 'template');
  void router.replace({ query: { ...route.query, template: undefined } });
});

watch(
  [userId, loadRequest],
  async ([accountId], _previous, onCleanup) => {
    brands.value = [];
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
      if (match) {
        loading.value = false;
        void focusBrand(match);
      } else {
        syncSavedBrand();
      }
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
    <header class="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div class="min-w-0">
        <h1 class="text-[26px] font-semibold leading-tight">
          {{ $t('page.brand.workspaceTitle') }}
        </h1>
        <p class="mt-2 text-sm text-muted-foreground">
          {{ $t('page.brand.workspaceDescription') }}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-3">
        <div v-if="brands.length" class="w-64">
          <Input
            v-model:value="search"
            allow-clear
            :aria-label="$t('page.brand.searchWorkspaces')"
            :placeholder="$t('page.brand.searchWorkspaces')"
          >
            <template #prefix>
              <Search class="size-4 text-muted-foreground" aria-hidden="true" />
            </template>
          </Input>
        </div>
        <Button
          v-if="allowsPage('page.sites')"
          aria-haspopup="dialog"
          :disabled="loading || failed"
          @click="showOverview = true"
        >
          <template #icon><Link2 class="size-4" /></template>
          {{ $t('sites.overview') }}
        </Button>
        <Button
          v-if="!loading"
          aria-haspopup="dialog"
          type="primary"
          @click="openCreate"
        >
          <template #icon><Plus class="size-4" /></template>
          {{ $t('page.brand.addWorkspace') }}
        </Button>
      </div>
    </header>

    <div v-if="loading" class="brand-grid">
      <Card v-for="index in 3" :key="index" class="brand-card">
        <Skeleton active avatar :paragraph="{ rows: 3 }" />
      </Card>
    </div>
    <Alert
      v-else-if="failed"
      :message="$t('page.brand.loadFailed')"
      show-icon
      type="error"
    >
      <template #action>
        <Button size="small" @click="loadRequest += 1"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('page.brand.reload') }}</Button
        >
      </template>
    </Alert>
    <Card v-else-if="!visibleBrands.length">
      <Empty
        :description="
          $t(brands.length ? 'page.brand.noMatches' : 'page.brand.noWorkspaces')
        "
        :image="Empty.PRESENTED_IMAGE_SIMPLE"
      />
    </Card>
    <div v-else class="brand-grid">
      <Card
        v-for="brand in visibleBrands"
        :id="`brand-card-${brand.id}`"
        :key="brand.id"
        :class="{ 'is-current': brand.id === savedBrandId }"
        class="brand-card"
      >
        <div class="flex items-start justify-between gap-2">
          <Avatar
            aria-hidden="true"
            class="brand-avatar !shrink-0 !font-semibold !text-primary [&:not(.ant-avatar-image)]:!bg-primary/10"
            shape="square"
            :size="44"
            :src="
              brand.draft_logo_file_id
                ? brandLogoUrl(brand.id, brand.draft_logo_file_id)
                : undefined
            "
            >{{ brand.code.slice(0, 2).toUpperCase() }}</Avatar
          >
          <div class="flex flex-wrap justify-end gap-1.5">
            <Tag v-if="brand.status === 'archived'" class="!m-0">{{
              $t('page.brand.archived')
            }}</Tag>
            <Tag v-if="brand.id === savedBrandId" class="!m-0" color="blue">{{
              $t('page.brand.currentBrand')
            }}</Tag>
          </div>
        </div>

        <h2 class="mt-4 min-w-0 text-lg font-semibold leading-tight">
          <button
            type="button"
            class="inline-flex max-w-full items-center gap-2 text-left hover:text-primary"
            :aria-pressed="brand.id === savedBrandId"
            :title="brand.internal_name"
            @click="selectBrand(brand)"
          >
            <Building2 aria-hidden="true" class="size-4 shrink-0" />
            <span class="truncate">{{ brand.internal_name }}</span>
          </button>
        </h2>
        <p
          v-if="brand.code !== brand.internal_name"
          class="mt-1 truncate text-xs text-muted-foreground"
          :title="brand.code"
        >
          {{ brand.code }}
        </p>
        <p
          v-if="brand.description"
          class="mt-2 line-clamp-2 break-words text-sm text-muted-foreground"
          :title="brand.description"
        >
          {{ brand.description }}
        </p>

        <dl class="brand-facts">
          <div class="min-w-0">
            <dt class="text-xs text-muted-foreground">
              {{ $t('page.brand.plannedDomain') }}
            </dt>
            <dd class="mt-1 flex min-w-0 flex-wrap items-center gap-2 text-sm">
              <span class="min-w-0 break-all">{{
                brand.planned_domain ?? $t('page.brand.notConfigured')
              }}</span>
              <Tag
                v-if="brand.domain_state"
                :color="domainLabels[brand.domain_state].color"
                class="!m-0"
              >
                {{ $t(domainLabels[brand.domain_state].key) }}
              </Tag>
            </dd>
          </div>
          <div
            v-if="
              brand.primary_domain &&
              brand.primary_domain !== brand.planned_domain
            "
            class="col-span-full min-w-0"
          >
            <dt class="text-xs text-muted-foreground">
              {{ $t('page.brand.primaryDomain') }}
            </dt>
            <dd class="mt-1 break-all text-sm">{{ brand.primary_domain }}</dd>
          </div>
          <div class="min-w-0">
            <dt class="text-xs text-muted-foreground">
              {{ $t('page.brand.publishedName') }}
            </dt>
            <dd
              class="mt-1 truncate text-sm"
              :class="{ 'text-muted-foreground': !brand.public_name }"
              :title="brand.public_name ?? undefined"
            >
              {{ brand.public_name ?? $t('page.brand.notPublished') }}
            </dd>
          </div>
        </dl>

        <footer class="brand-footer">
          <div
            class="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground"
          >
            <span>{{ $t('page.brand.updatedAt') }}</span>
            <time :datetime="brand.updated_at" class="tabular-nums">{{
              displayTime(brand.updated_at)
            }}</time>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <Button
              aria-haspopup="dialog"
              size="small"
              type="default"
              @click="openEdit($event, brand)"
              ><template #icon
                ><SquarePen aria-hidden="true" class="size-4"
              /></template>
              {{
                $t(
                  allows('brand.draft.edit') && brand.status === 'active'
                    ? 'page.brand.editDetails'
                    : 'page.brand.details',
                )
              }}
            </Button>
            <Button v-if="!isAdmin && brand.status === 'active'" :disabled="pending.has(brand.id)" size="small"
              @click="request = { type: 'brand_update', brand }">
              <template #icon><SquarePen class="size-4" /></template>{{ $t('management-requests.brandEdit') }}
            </Button>
            <RouterLink v-if="allowsPage('page.reviews') && pending.get(brand.id)?.id" class="text-sm text-primary"
              :to="{name:'ManagementRequestDetail',params:{requestId:pending.get(brand.id)?.id}}">
              {{ $t('management-requests.pending') }}
            </RouterLink>
            <Tag v-else-if="pending.has(brand.id)" color="gold">{{ $t('management-requests.pending') }}</Tag>
            <Button
              v-if="isAdmin || brand.status === 'active'"
              :disabled="pending.has(brand.id)"
              aria-haspopup="dialog"
              danger
              size="small"
              @click="openDelete(brand)"
            >
              <template #icon
                ><Trash2 aria-hidden="true" class="size-4"
              /></template>
              {{ $t('page.brand.delete') }}
            </Button>
          </div>
        </footer>
      </Card>
    </div>

    <Modal
      :open="deleteTarget !== undefined"
      :cancel-button-props="{
        disabled: deleting,
        icon: h(X, { class: 'size-4' }),
      }"
      :cancel-text="$t('catalog.cancel')"
      :closable="!deleting"
      :confirm-loading="deleting"
      :keyboard="!deleting"
      :mask-closable="!deleting"
      :ok-button-props="{ danger: true, icon: h(Trash2, { class: 'size-4' }) }"
      :ok-text="$t('page.brand.delete')"
      :title="$t('page.brand.deleteTitle')"
      :width="400"
      centered
      @cancel="cancelDelete"
      @ok="confirmDelete"
    >
      <p v-if="deleteTarget" class="m-0 break-words">
        {{
          $t('page.brand.deleteConfirm', { name: deleteTarget.internal_name })
        }}
      </p>
      <Alert
        v-if="deleteError"
        class="mt-3"
        :message="deleteError"
        show-icon
        type="error"
      />
    </Modal>

    <RequestDialog v-if="request" fixed :brand="request.brand" :request-types="[request.type]"
      :brand-options="orderedBrands.map(item => ({ label:item.internal_name, value:item.id }))"
      @close="request = undefined" @created="requested" />
    <ProfileModal
      class="w-[960px]"
      centered
      :fullscreen-button="false"
      :show-confirm-button="profile?.canEdit === true"
      :confirm-disabled="!profile?.canSave"
      :submitting="profile?.saving === true"
      :z-index="990"
      :cancel-text="profile?.canEdit ? undefined : $t('catalog.closeDetails')"
      :confirm-text="$t('page.brand.save')"
      content-class="px-5 py-5 sm:px-6"
      :title="$t('page.brand.addWorkspace')"
    >
      <BrandProfile
        v-if="creatingBrand"
        ref="profile"
        :can-edit="isAdmin"
        :can-manage="isAdmin"
        @saved="onBrandCreated"
      />
    </ProfileModal>
    <Modal
      v-model:open="showOverview"
      :title="$t('sites.overview')"
      :width="1180"
      :footer="null"
      centered
      destroy-on-close
    >
      <DomainOverview v-if="showOverview" :brands="orderedBrands" @select="openSites" />
    </Modal>
    <BrandEditDrawer ref="editDrawer" @saved="saveWorkspace" @domains-changed="refreshDomain" />
  </StaffPage>
</template>

<style scoped>
.brand-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 360px), 1fr));
  gap: 18px;
}

.brand-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  scroll-margin-block: 24px;
  border-radius: 12px;
  transition: border-color 150ms ease;
}

.brand-card:hover,
.brand-card.is-current {
  border-color: hsl(var(--primary) / 55%);
}

.brand-card :deep(.ant-card-body) {
  display: flex;
  flex: 1;
  flex-direction: column;
  padding: 22px;
}

.brand-avatar.ant-avatar-image :deep(img) {
  object-fit: contain;
}

.brand-facts {
  display: grid;
  grid-template-columns: minmax(0, 1.75fr) minmax(0, 1fr);
  gap: 10px 14px;
  margin-block: 16px 18px;
}

.brand-footer {
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid hsl(var(--border));
}
</style>
