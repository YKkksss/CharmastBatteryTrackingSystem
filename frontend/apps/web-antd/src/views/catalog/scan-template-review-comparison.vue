<script lang="ts" setup>
import type { ScanTemplateComparison } from '#/api/core/scan-template-reviews';
import type { ScanLanguageProgress } from '#/api/core/scan-translations';

import { computed, ref } from 'vue';

import {
  Alert,
  Button,
  Descriptions,
  DescriptionsItem,
  Select,
  Skeleton,
  Space,
  TabPane,
  Tabs,
  Tag,
} from 'ant-design-vue';

import { scanTemplateReviewApi } from '#/api/core/scan-template-reviews';
import { scanTranslationErrorMessage } from '#/api/core/scan-translations';
import { $t } from '#/locales';

import { useCatalogLoad } from './catalog-state';
import { scanPreviewLanguageOptions } from './content-languages';
import ModelQrChangeList from './model-qr-change-list.vue';

const props = defineProps<{
  comparison: ScanTemplateComparison;
  reviewId: string;
}>();
const activeTab = ref('layout');
const locale = ref<string>();
const translations = useCatalogLoad(
  computed(() =>
    locale.value ? { id: props.reviewId, locale: locale.value } : undefined,
  ),
  ({ id, locale }, signal) =>
    scanTemplateReviewApi.comparison(id, signal, locale),
);
const languageOptions = computed(() => {
  const current = props.comparison;
  const previous = current.available
    ? current.previous_translation_progress
    : [];
  return scanPreviewLanguageOptions([
    ...new Set(
      [...current.translation_progress, ...previous].map((row) => row.locale),
    ),
  ]);
});
const selectedLocale = computed(
  () =>
    locale.value ??
    (props.comparison.available
      ? props.comparison.locale
      : languageOptions.value[0]?.value),
);
const selectedComparison = computed(() => {
  const data = locale.value ? translations.data.value : props.comparison;
  return data?.available && data.locale === selectedLocale.value
    ? data
    : undefined;
});
const previousStatus = computed(() =>
  selectedComparison.value?.previous_translation_progress.find(
    (row) => row.locale === selectedLocale.value,
  ),
);
const selectedStatus = computed(() =>
  props.comparison.translation_progress.find(
    (row) => row.locale === selectedLocale.value,
  ),
);

function statusLabel(row: ScanLanguageProgress | undefined) {
  if (!row) return '—';
  return `${$t(`scan-translations.status.${row.status}`)} · ${row.done}/${row.total}`;
}
</script>

<template>
  <Alert
    v-if="!comparison.available"
    :message="$t('reviews.templateComparison.legacy')"
    show-icon
    type="info"
  />
  <template v-else>
    <Descriptions bordered :column="{ xs: 1, sm: 2 }" size="small">
      <DescriptionsItem
        :label="
          $t(`reviews.templateComparison.baseline.${comparison.baseline}`)
        "
      >
        <template v-if="comparison.before">
          {{ comparison.before.name }}
          <template v-if="comparison.before.version"
            >· V{{ comparison.before.version }}</template
          >
        </template>
        <template v-else>{{
          $t('reviews.templateComparison.noBaseline')
        }}</template>
      </DescriptionsItem>
      <DescriptionsItem :label="$t('reviews.frozen')">
        <template v-if="comparison.after">
          {{ comparison.after.name }}
          <template v-if="comparison.after.version"
            >· V{{ comparison.after.version }}</template
          >
          <Tag v-if="comparison.restored_from_version" class="ms-2">
            {{
              $t('reviews.templateComparison.restoreSource', {
                version: comparison.restored_from_version,
              })
            }}
          </Tag>
        </template>
        <template v-else>{{
          $t('reviews.templateComparison.deleteTarget')
        }}</template>
      </DescriptionsItem>
    </Descriptions>
    <Tabs v-model:active-key="activeTab">
      <TabPane key="layout" :tab="$t('reviews.differences')">
        <ModelQrChangeList :changes="comparison.changes" />
        <Alert
          v-if="!comparison.materials_comparable"
          :message="$t('reviews.templateComparison.noMaterialBaseline')"
          class="my-3"
          type="info"
          show-icon
        />
        <Descriptions
          v-if="comparison.materials.length"
          :column="{ xs: 1, sm: 2 }"
          :title="$t('reviews.templateComparison.materials')"
          bordered
          size="small"
        >
          <DescriptionsItem
            v-for="asset in comparison.materials"
            :key="asset.label"
            :label="asset.label"
          >
            <span class="break-all">{{ asset.value }}</span>
          </DescriptionsItem>
        </Descriptions>
      </TabPane>
      <TabPane
        key="translations"
        :tab="$t('reviews.templateComparison.translationDiff')"
      >
        <template v-if="languageOptions.length">
          <Space class="mb-3" wrap>
            <Select
              :value="selectedLocale"
              :aria-label="$t('scan-translations.target')"
              :options="languageOptions"
              class="w-52"
              @change="locale = String($event)"
            />
            <Tag v-if="previousStatus">
              {{
                $t('reviews.templateComparison.beforeLanguage', {
                  status: statusLabel(previousStatus),
                })
              }}
            </Tag>
            <Tag
              v-if="selectedStatus"
              :color="selectedStatus.status === 'failed' ? 'error' : undefined"
            >
              {{ statusLabel(selectedStatus) }}
            </Tag>
          </Space>
          <Alert
            v-if="selectedStatus?.error"
            :message="scanTranslationErrorMessage(selectedStatus.error)"
            class="mb-3"
            type="warning"
            show-icon
          />
          <Alert
            v-if="translations.error.value"
            :message="translations.error.value"
            class="mb-3"
            type="error"
            show-icon
          >
            <template #action>
              <Button size="small" @click="translations.reload">{{
                $t('catalog.reload')
              }}</Button>
            </template>
          </Alert>
          <Skeleton v-else-if="translations.loading.value" active />
          <ModelQrChangeList
            v-else-if="selectedComparison"
            :changes="selectedComparison.translation_changes"
          />
        </template>
        <Alert
          v-else
          :message="$t('reviews.templateComparison.noTranslationSnapshot')"
          type="info"
          show-icon
        />
      </TabPane>
    </Tabs>
  </template>
</template>
