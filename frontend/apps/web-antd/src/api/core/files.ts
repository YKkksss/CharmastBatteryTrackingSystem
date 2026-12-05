import type { CatalogPage, CatalogQuery } from './catalog';

import { requestClient } from '#/api/request';

export interface FileCategory {
  code: string;
  display_name: string;
  id: string;
  is_active: boolean;
}

export interface FileVersion {
  byte_size: number;
  id: string;
  media_type: string;
  original_filename: string;
  sha256: string;
  uploaded_at: string;
  uploaded_by_name: string;
  version_label: null | string;
  version_no: number;
}

export interface LibraryFile {
  category_name: string;
  current_version: FileVersion;
  display_name: string;
  grant_id: string;
  id: string;
  owner_brand_name: string;
}

export interface AuthorizedFileVersion extends FileVersion {
  grant_id: string;
}

export interface BatchAttachmentInput {
  description: string;
  display_name: string;
  file_version_id: string;
  grant_id: string;
  role?:
    | 'attachment'
    | 'declaration'
    | 'manual'
    | 'product_image'
    | 'report'
    | 'symbol';
  slot_key: string;
  visible: boolean;
}

export interface BatchAttachment extends BatchAttachmentInput {
  available: boolean;
  category_name: null | string;
  file_id: string;
  media_type: string;
  original_filename: string;
  version_label: null | string;
  version_no: number;
}

export interface BatchAttachmentDraft {
  attachments: BatchAttachment[];
  revision_id: string;
  version: number;
}

export interface UploadSession {
  byte_size: number | null;
  error: { code: string; message: string } | null;
  id: string;
  media_type: null | string;
  sha256: null | string;
  status:
    | 'consumed'
    | 'expired'
    | 'failed'
    | 'pending'
    | 'ready'
    | 'uploaded'
    | 'verifying';
  upload_target: null | {
    headers: Record<string, string>;
    mode: 'stream';
    url: string;
  };
}

interface CreateLibraryFile {
  category_id: string;
  display_name: string;
  duplicate_action: 'create_distinct' | 'return_existing';
  owner_brand_id: string;
  reuse_file_version_id?: string;
  upload_id: string;
  version_label?: string;
}

interface RegisteredFile {
  file: LibraryFile;
  grant_id: string;
  reused_blob: boolean;
  version: FileVersion;
}

const uploadsPath = '/file-upload-sessions';

function uploadPath(id: string) {
  return `${uploadsPath}/${encodeURIComponent(id)}`;
}

function batchAttachmentsPath(brand: string, batch: string) {
  return `/brands/${encodeURIComponent(brand)}/batches/${encodeURIComponent(batch)}/draft/attachments`;
}

function idempotency(key: string) {
  return { 'Idempotency-Key': key };
}

export function fileContentUrl(
  fileId: string,
  versionId: string,
  download = false,
) {
  const file = encodeURIComponent(fileId);
  const version = encodeURIComponent(versionId);
  return `/api/v1/files/${file}/versions/${version}/content${download ? '?disposition=attachment' : ''}`;
}

export const libraryApi = {
  batchAttachments(brand: string, batch: string, signal: AbortSignal) {
    return requestClient.get<BatchAttachmentDraft>(
      batchAttachmentsPath(brand, batch),
      {
        signal,
      },
    );
  },
  categories(signal: AbortSignal) {
    return requestClient.get<CatalogPage<FileCategory>>('/file-categories', {
      params: { is_active: true, page_size: 100 },
      signal,
    });
  },
  create(body: CreateLibraryFile, key: string, signal: AbortSignal) {
    return requestClient.post<RegisteredFile>('/files', body, {
      headers: idempotency(key),
      signal,
    });
  },
  getUpload(id: string, signal: AbortSignal) {
    return requestClient.get<UploadSession>(uploadPath(id), { signal });
  },
  list(params: CatalogQuery & { use_brand_id?: string }, signal: AbortSignal) {
    return requestClient.get<CatalogPage<LibraryFile>>('/files', {
      params,
      signal,
    });
  },
  saveBatchAttachments(
    brand: string,
    batch: string,
    attachments: BatchAttachmentInput[],
    version: number,
    signal: AbortSignal,
  ) {
    return requestClient.put<BatchAttachmentDraft>(
      batchAttachmentsPath(brand, batch),
      { attachments },
      { headers: { 'If-Match': `"${version}"` }, signal },
    );
  },
  start(file: File, mediaType: string, key: string, signal: AbortSignal) {
    return requestClient.post<UploadSession>(
      uploadsPath,
      {
        byte_size: file.size,
        media_type: mediaType,
        original_filename: file.name,
        purpose: 'library',
      },
      { headers: idempotency(key), signal },
    );
  },
  transfer(
    session: UploadSession,
    file: File,
    progress: (sent: number) => void,
    signal: AbortSignal,
  ) {
    const endpoint = `${uploadPath(session.id)}/content`;
    if (
      session.upload_target?.mode !== 'stream' ||
      session.upload_target.url !== `/api/v1${endpoint}`
    ) {
      throw new Error('INVALID_UPLOAD_TARGET');
    }
    return requestClient.put<void>(endpoint, file, {
      headers: session.upload_target.headers,
      onUploadProgress: (event) => progress(event.loaded),
      responseReturn: 'body',
      signal,
      timeout: 8 * 60 * 1000,
    });
  },
  verify(id: string, key: string, signal: AbortSignal) {
    return requestClient.post(
      `${uploadPath(id)}/complete`,
      {},
      { headers: idempotency(key), signal },
    );
  },
  versions(
    file: string,
    params: { page: number; use_brand_id: string },
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<AuthorizedFileVersion>>(
      `/files/${encodeURIComponent(file)}/versions`,
      { params: { ...params, page_size: 10 }, signal },
    );
  },
};
