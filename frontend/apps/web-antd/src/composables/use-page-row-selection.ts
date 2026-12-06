import type { TableProps } from 'ant-design-vue';

import { computed, shallowRef, watch } from 'vue';

export function usePageRowSelection(pageSource: () => unknown) {
  const selectedRowKeys = shallowRef<(number | string)[]>([]);

  function clearSelection() {
    selectedRowKeys.value = [];
  }

  watch(pageSource, clearSelection);

  const rowSelection = computed<NonNullable<TableProps['rowSelection']>>(
    () => ({
      columnWidth: 42,
      selectedRowKeys: selectedRowKeys.value,
      onChange: (keys) => {
        selectedRowKeys.value = keys;
      },
    }),
  );

  return { clearSelection, rowSelection };
}
