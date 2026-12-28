import type { ModelQrExportFormat, ModelQrOutputSize } from '#/api/core/model-qr';

import { onScopeDispose, ref } from 'vue';

import { modelQrApi, modelQrExportFormats } from '#/api/core/model-qr';
import { maxQrBatches, qrApi } from '#/api/core/qr';
import { getApiMessage } from '#/api/request';
import { $t } from '#/locales';

export function useModelQrExport() {
  const exporting = ref(false);
  const exportError = ref('');
  const exportRunId = ref<string>();
  let pending: undefined | { id?: string; key: string; selection: string };
  let controller: AbortController | undefined;

  onScopeDispose(() => controller?.abort());

  async function exportSelected(
    ids: string[],
    selected: ModelQrExportFormat[],
    size: ModelQrOutputSize,
  ) {
    const formats = modelQrExportFormats.filter((item) => selected.includes(item));
    if (exporting.value || !ids.length || !formats.length) return false;
    if (ids.length > maxQrBatches) {
      exportError.value = $t('model-qr.exportLimit', { max: maxQrBatches });
      return false;
    }

    const qrIds = [...new Set(ids)].sort();
    const selection = JSON.stringify([qrIds, formats, size]);
    if (pending?.selection !== selection) {
      pending = { key: crypto.randomUUID(), selection };
    }
    const request = pending;
    const { signal } = (controller = new AbortController());
    exporting.value = true;
    exportError.value = '';

    try {
      request.id ??= (
        await modelQrApi.createExport(qrIds, formats, size, request.key, signal)
      ).resource_id;
      exportRunId.value = request.id;
      for (;;) {
        const job = await qrApi.run(request.id, signal);
        if (job.state === 'failed' || job.expired) {
          pending = undefined;
          exportError.value = $t('qr.exportFailed');
          return false;
        }
        if (job.state === 'succeeded') {
          const artifact = job.artifacts.find(
            (item) => item.id === 'qr-export.zip',
          );
          if (!artifact) throw new Error($t('qr.exportFailed'));
          const link = document.createElement('a');
          link.href = qrApi.artifact(job.id, artifact.id);
          link.download = artifact.filename;
          link.click();
          pending = undefined;
          return true;
        }
        await new Promise<void>((resolve) => setTimeout(resolve, 1000));
        if (signal.aborted) return false;
      }
    } catch (error) {
      if (!signal.aborted)
        exportError.value = getApiMessage(error, $t('qr.exportFailed'));
      return false;
    } finally {
      exporting.value = false;
      controller = undefined;
    }
  }

  return { exportError, exportRunId, exportSelected, exporting };
}
