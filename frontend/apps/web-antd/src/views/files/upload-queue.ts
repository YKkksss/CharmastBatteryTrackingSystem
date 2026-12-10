import type { UploadSession } from '#/api/core/files';

import { libraryApi } from '#/api/core/files';
import { getApiErrorCode, getApiMessage } from '#/api/request';
import { $t } from '#/locales';

const mediaTypes: Record<string, string> = {
  gif: 'image/gif',
  jpeg: 'image/jpeg',
  jpg: 'image/jpeg',
  pdf: 'application/pdf',
  png: 'image/png',
  webp: 'image/webp',
};

export const acceptedFiles = Object.keys(mediaTypes)
  .map((extension) => `.${extension}`)
  .join(',');

interface ReuseCandidate {
  display_name: string;
  file_version_id: string;
  original_filename: string;
  version_no: number;
}

export interface UploadItem {
  brand?: string;
  category?: string;
  distinct: boolean;
  error: string;
  id: string;
  mediaType: string;
  modelIds?: string[];
  name: string;
  progress: number;
  replay?: { key: string; payload: string };
  reuseOptions: { label: string; value: string }[];
  reuseVersion?: string;
  reused: boolean;
  session?: UploadSession;
  source: File;
  stage:
    | 'ready'
    | 'saved'
    | 'saving'
    | 'transferring'
    | 'verifying'
    | 'waiting';
  uploadKey: string;
  verificationKey: string;
  version: string;
}

export interface UploadRequest {
  brand: string;
  category: string;
  item: UploadItem;
  targetFileId?: string;
}

export function createUploadItem(source: File): UploadItem | undefined {
  const extension = source.name.split('.').at(-1)?.toLowerCase() ?? '';
  const mediaType = Object.values(mediaTypes).includes(source.type)
    ? source.type
    : mediaTypes[extension];
  if (!mediaType || source.size === 0) return;
  return {
    distinct: false,
    error: '',
    id: crypto.randomUUID(),
    mediaType,
    name: (source.name.replace(/\.[^.]+$/, '') || source.name).slice(0, 160),
    progress: 0,
    reuseOptions: [],
    reused: false,
    source,
    stage: 'waiting',
    uploadKey: crypto.randomUUID(),
    verificationKey: crypto.randomUUID(),
    version: '',
  };
}

export function clearReuseOptions(item: UploadItem) {
  if (item.reuseOptions.length) item.error = '';
  item.reuseOptions = [];
  item.reuseVersion = undefined;
}

function expiredOrFailed(session: UploadSession) {
  return session.status === 'expired' || session.status === 'failed';
}

function resetSession(item: UploadItem) {
  item.session = undefined;
  item.progress = 0;
  item.replay = undefined;
  item.uploadKey = crypto.randomUUID();
  item.verificationKey = crypto.randomUUID();
}

async function prepare(item: UploadItem, signal: AbortSignal) {
  let session = item.session;
  if (session?.status === 'ready') return session;
  item.stage = 'transferring';
  if (session) {
    session = await libraryApi.getUpload(session.id, signal);
    if (expiredOrFailed(session)) {
      resetSession(item);
      session = undefined;
    }
  }
  session ??= await libraryApi.start(
    item.source,
    item.mediaType,
    item.uploadKey,
    signal,
  );
  item.session = session;
  const { id } = session;
  if (session.status === 'pending') {
    await libraryApi.transfer(
      session,
      item.source,
      (sent) => {
        item.progress = Math.min(
          100,
          Math.round((sent * 100) / item.source.size),
        );
      },
      signal,
    );
    session = await libraryApi.getUpload(id, signal);
  }
  if (session.status === 'uploaded') {
    await libraryApi.verify(id, item.verificationKey, signal);
  }
  item.progress = 100;
  item.stage = 'verifying';
  for (let round = 0; round < 36; round += 1) {
    signal.throwIfAborted();
    item.session = await libraryApi.getUpload(id, signal);
    if (item.session.status === 'ready') return item.session;
    if (expiredOrFailed(item.session)) {
      item.error = item.session.error?.message ?? $t('files.uploadExpired');
      return;
    }
    await new Promise<void>((resolve) => globalThis.setTimeout(resolve, 1000));
  }
  item.error = $t('files.continueVerify');
}

function recordFailure(item: UploadItem, error: unknown) {
  const code = getApiErrorCode(error);
  if (code === 'UPLOAD_EXPIRED') resetSession(item);
  if (code === 'FILE_DUPLICATE_AMBIGUOUS') {
    const failure = error as {
      response?: { data?: { details?: { candidates?: ReuseCandidate[] } } };
    };
    const candidates = failure.response?.data?.details?.candidates ?? [];
    item.reuseOptions = candidates.map((candidate) => ({
      label: `${candidate.display_name} · ${candidate.original_filename} · V${candidate.version_no} · ${candidate.file_version_id.slice(-8)}`,
      value: candidate.file_version_id,
    }));
    item.reuseVersion = undefined;
  }
  item.error = getApiMessage(error, $t('files.uploadFailed'));
}

async function uploadAndSave(
  { brand, category, item, targetFileId }: UploadRequest,
  signal: AbortSignal,
) {
  item.error = '';
  try {
    const session = await prepare(item, signal);
    if (!session || signal.aborted) return false;
    item.stage = 'saving';
    const payload = {
      category_id: category,
      display_name: item.name.trim(),
      duplicate_action: item.distinct
        ? ('create_distinct' as const)
        : ('return_existing' as const),
      owner_brand_id: brand,
      model_ids: item.modelIds?.length ? item.modelIds : undefined,
      reuse_file_version_id: item.distinct ? undefined : item.reuseVersion,
      upload_id: session.id,
      version_label: item.version.trim() || undefined,
    };
    const versionPayload = {
      upload_id: session.id,
      version_label: payload.version_label,
    };
    const serialized = JSON.stringify(targetFileId ? versionPayload : payload);
    if (item.replay?.payload !== serialized) {
      item.replay = { key: crypto.randomUUID(), payload: serialized };
    }
    const result = targetFileId
      ? await libraryApi.addVersion(
          targetFileId,
          versionPayload,
          item.replay.key,
          signal,
        )
      : await libraryApi.create(payload, item.replay.key, signal);
    item.reused = result.reused_blob;
    item.stage = 'saved';
    return true;
  } catch (error) {
    if (!signal.aborted) recordFailure(item, error);
    return false;
  } finally {
    if (item.stage !== 'saved') {
      item.stage = item.session?.status === 'ready' ? 'ready' : 'waiting';
    }
  }
}

export async function runUploadQueue(
  requests: UploadRequest[],
  signal: AbortSignal,
) {
  let next = 0;
  let saved = 0;
  const workers = Array.from(
    { length: Math.min(2, requests.length) },
    async () => {
      while (!signal.aborted) {
        const request = requests[next++];
        if (!request) return;
        if (await uploadAndSave(request, signal)) saved += 1;
      }
    },
  );
  await Promise.all(workers);
  return saved;
}
