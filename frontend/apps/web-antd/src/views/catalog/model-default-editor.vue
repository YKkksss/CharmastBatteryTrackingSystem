<script lang="ts" setup>
import type {
  BatchBasicInfo,
  CatalogModel,
  CatalogModelDefaults,
} from '#/api/core/catalog';

import { onScopeDispose, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { RotateCw } from '@vben/icons';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  DescriptionsItem,
  Form,
} from 'ant-design-vue';

import { catalogApi } from '#/api/core/catalog';
import { getApiMessage } from '#/api/request';
import ReadonlyValue from '#/components/readonly-value.vue';
import { useDialogDismiss } from '#/composables/use-dialog-dismiss';
import { $t } from '#/locales';

import BasicInfoFields from './basic-info-fields.vue';
import {
  preserveBasicEdits,
  trimBasicInfo,
  useCatalogEditor,
} from './catalog-editor-state';
import { basicFields } from './catalog-state';

const props = defineProps<{ brandId: string; model: CatalogModel }>();
const emit = defineEmits<{ saved: [] }>();
const { error, persist, reset, saving, stale } = useCatalogEditor();
const snapshot = shallowRef<CatalogModelDefaults>();
const fields = ref<BatchBasicInfo>({});
const reading = ref(false);
const reloaded = ref(false);
let controller: AbortController | undefined;

const [Modal, modalApi] = useVbenModal({
  onBeforeClose: () => !saving.value,
  onClickOutside() {
    dismissOutside();
  },
  onClosed() {
    snapshot.value = undefined;
    fields.value = {};
    reset();
  },
  onConfirm: save,
  onOpenChange(open) {
    if (!open) controller?.abort();
  },
});
const dismissOutside = useDialogDismiss({
  close: () => modalApi.close(),
  isBusy: () => saving.value,
  isDirty: () =>
    basicFields.some(
      (field) =>
        (fields.value[field] ?? '') !==
        (snapshot.value?.basic_info[field] ?? ''),
    ),
  save,
});

onScopeDispose(() => controller?.abort());

async function readLatest() {
  if (reading.value || saving.value) return;
  const base = snapshot.value;
  const request = new AbortController();
  controller = request;
  reading.value = true;
  error.value = '';
  try {
    const latest = await catalogApi.modelDefaults(
      props.brandId,
      props.model.id,
      request.signal,
    );
    if (request.signal.aborted) return;
    fields.value = base
      ? preserveBasicEdits(base.basic_info, fields.value, latest.basic_info)
      : { ...latest.basic_info };
    snapshot.value = latest;
    reloaded.value = Boolean(base);
    reset();
  } catch (reason) {
    if (!request.signal.aborted) {
      error.value = getApiMessage(reason, $t('catalog.loadFailed'));
    }
  } finally {
    if (!request.signal.aborted) reading.value = false;
  }
}

function open() {
  reset();
  reading.value = false;
  reloaded.value = false;
  snapshot.value = undefined;
  fields.value = {};
  modalApi.open();
  void readLatest();
}

async function save() {
  const version = snapshot.value?.version;
  if (version === undefined || reading.value) return;
  await persist(
    () =>
      catalogApi.updateModelDefaults(
        props.brandId,
        props.model.id,
        trimBasicInfo(fields.value),
        version,
      ),
    () => {
      emit('saved');
      modalApi.close();
    },
  );
}

defineExpose({ open });
</script>

<template>
  <Modal
    class="w-[720px]"
    animation-type="scale"
    centered
    open-auto-focus
    :fullscreen-button="false"
    :z-index="1000"
    content-class="grid content-start gap-4 px-4 py-5 sm:px-6"
    :confirm-text="$t('catalog.saveModelDefaults')"
    :loading="reading"
    :show-confirm-button="Boolean(snapshot) && !stale"
    :submitting="saving"
    :title="$t('catalog.editModelDefaults')"
  >
    <Alert v-if="error" :message="error" show-icon type="error">
      <template v-if="stale || !snapshot" #action>
        <Button size="small" @click="readLatest"
          ><template #icon
            ><RotateCw aria-hidden="true" class="size-4" /></template
          >{{ $t('catalog.reload') }}</Button
        >
      </template>
    </Alert>
    <Alert
      v-else-if="reloaded"
      :message="$t('catalog.reloadedWithEdits')"
      show-icon
      type="info"
    />
    <template v-if="snapshot">
      <Card
        :title="$t('catalog.defaultVersions')"
        class="dialog-form-section"
        size="small"
      >
        <Descriptions
          :column="{ xs: 1, sm: 2 }"
          class="readonly-descriptions"
          layout="vertical"
          size="small"
        >
          <DescriptionsItem :label="$t('catalog.brandModel')">
            <ReadonlyValue
              :label="$t('catalog.brandModel')"
              :value="model.brand_model"
            />
          </DescriptionsItem>
          <DescriptionsItem :label="$t('catalog.adoptedVersion')">
            <ReadonlyValue
              :label="$t('catalog.adoptedVersion')"
              :value="
                snapshot.adopted_version ?? $t('catalog.noAdoptedVersion')
              "
            />
          </DescriptionsItem>
        </Descriptions>
      </Card>
      <Form
        :disabled="reading || saving || stale"
        layout="vertical"
        @finish="save"
      >
        <Card
          :title="$t('catalog.modelDefaults')"
          class="dialog-form-section"
          size="small"
        >
          <p class="mb-3 text-sm text-muted-foreground">
            {{ $t('catalog.modelDefaultsHelp') }}
          </p>
          <BasicInfoFields
            id-prefix="model-default"
            :values="fields"
            @change="(field, value) => (fields[field] = value)"
          />
        </Card>
      </Form>
    </template>
  </Modal>
</template>
