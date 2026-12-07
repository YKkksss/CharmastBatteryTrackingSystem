<script lang="ts" setup>
import type { ModelImportPreviewRow } from '#/api/core/model-import';

import { computed } from 'vue';

import { Tag } from 'ant-design-vue';

import { $t } from '#/locales';

import { reviewImportRow } from './model-import-batch';

const props = defineProps<{ ready: boolean; row: ModelImportPreviewRow }>();
const review = computed(() => reviewImportRow(props.row));
</script>

<template>
  <div class="grid min-w-0 gap-3 px-4 pb-4 text-sm">
    <p
      v-if="ready && row.existing_model_id && row.planned_batch_count"
      class="m-0 text-muted-foreground"
    >
      {{ $t('model-import.reuseHelp') }}
    </p>
    <div v-if="review.colors.length" class="grid gap-2">
      <div class="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span>{{
          $t('model-import.colorsDetected', { count: review.colors.length })
        }}</span>
        <template v-if="ready && row.planned_batch_count !== undefined">
          <span v-if="row.planned_batch_count" class="text-primary">
            {{
              $t('model-import.plannedBatches', {
                count: row.planned_batch_count,
              })
            }}
          </span>
          <span v-else class="text-muted-foreground">
            {{ $t('model-import.noBatchDrafts') }}
          </span>
        </template>
      </div>
      <div class="flex flex-wrap gap-2">
        <Tag
          v-for="color in review.colors"
          :key="color.name"
          class="m-0 max-w-full whitespace-normal wrap-anywhere"
          :color="
            color.reused === undefined
              ? undefined
              : color.reused
                ? 'blue'
                : 'green'
          "
        >
          {{ color.name
          }}<span v-if="color.reused !== undefined">{{
            $t(
              color.reused
                ? 'model-import.reuseColor'
                : 'model-import.newColor',
            )
          }}</span>
        </Tag>
      </div>
    </div>
    <p v-else-if="!row.errors.length" class="m-0 text-muted-foreground">
      {{ $t('model-import.noColors') }}
    </p>
    <div
      v-if="row.errors.length || row.warnings.length"
      class="grid min-w-0 gap-1.5 text-xs"
    >
      <p
        v-for="error in row.errors"
        :key="error"
        class="m-0 wrap-anywhere text-destructive"
      >
        {{ error }}
      </p>
      <p
        v-for="warning in row.warnings"
        :key="warning"
        class="m-0 wrap-anywhere text-muted-foreground"
      >
        {{ warning }}
      </p>
    </div>
    <section
      v-if="review.fields?.length"
      class="grid min-w-0 gap-2 border-t border-border pt-3"
    >
      <h4 class="m-0 text-sm font-medium">
        {{ $t('model-import.reviewFields') }}
      </h4>
      <dl class="m-0 grid gap-x-5 gap-y-3 sm:grid-cols-2">
        <div
          v-for="field in review.fields"
          :key="field.cell"
          class="min-w-0 wrap-anywhere"
          :class="{ 'text-destructive': field.invalid }"
        >
          <dt
            class="mb-1 text-xs"
            :class="{ 'text-muted-foreground': !field.invalid }"
          >
            <span class="me-1.5 font-medium">{{ field.cell }}</span>{{ field.label }}
          </dt>
          <dd class="m-0 whitespace-pre-wrap">{{ field.value }}</dd>
        </div>
      </dl>
    </section>
  </div>
</template>
