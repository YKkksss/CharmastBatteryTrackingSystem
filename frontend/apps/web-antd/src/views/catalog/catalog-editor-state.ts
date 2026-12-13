import type { BatchBasicInfo } from '#/api/core/catalog';

import { ref } from 'vue';

import { message } from 'ant-design-vue';

import { getApiMessage, getHttpStatus } from '#/api/request';
import { $t } from '#/locales';

import { basicFields } from './catalog-state';

export function trimBasicInfo(info: BatchBasicInfo) {
  const values: BatchBasicInfo = {};
  for (const field of basicFields) {
    const value = info[field]?.trim();
    if (value) values[field] = value;
  }
  return values;
}

export function preserveBasicEdits(
  original: BatchBasicInfo,
  edited: BatchBasicInfo,
  latest: BatchBasicInfo,
) {
  const values = { ...latest };
  for (const field of basicFields) {
    if ((edited[field] ?? '') !== (original[field] ?? '')) {
      values[field] = edited[field] ?? '';
    }
  }
  return values;
}

export function useCatalogEditor() {
  const error = ref('');
  const saving = ref(false);
  const stale = ref(false);
  let pending: { hash: string; key: string } | undefined;

  function reset() {
    error.value = '';
    stale.value = false;
    pending = undefined;
  }

  function idempotencyKey(payload: object) {
    const hash = JSON.stringify(payload);
    if (pending?.hash !== hash) pending = { hash, key: crypto.randomUUID() };
    return pending.key;
  }

  async function persist<T>(
    commit: () => Promise<T>,
    success: (result: T) => void,
    onFailure?: (reason: unknown) => void,
  ) {
    if (saving.value || stale.value) return;
    saving.value = true;
    error.value = '';
    let result: T;
    try {
      result = await commit();
    } catch (reason) {
      stale.value = getHttpStatus(reason) === 412;
      error.value = stale.value
        ? $t('catalog.stale')
        : getApiMessage(reason, $t('catalog.saveFailed'));
      onFailure?.(reason);
      return;
    } finally {
      saving.value = false;
    }
    message.success($t('catalog.saved'));
    success(result);
  }

  return { error, idempotencyKey, persist, reset, saving, stale };
}
