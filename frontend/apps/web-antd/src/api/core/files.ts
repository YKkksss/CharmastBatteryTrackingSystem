import type { CatalogPage, CatalogQuery } from './catalog';

import { requestClient } from '#/api/request';

export interface FileCategory {
  code: string;
  display_name: string;
  id: string;
  is_active: boolean;
  sort_order: number;
}

export interface FileVersion {
  byte_size: number;
  id: string;
  media_type: string;
  original_filename: string;
  purge_after?: null | string;
  sha256: string;
  trashed_at?: null | string;
  uploaded_at: string;
  uploaded_by_name: string;
  version_label: null | string;
  version_no: number;
}

export interface LibraryFile {
  category_id: string;
  category_name: string;
  current_version: FileVersion;
  display_name: string;
  grant_id: null | string;
  id: string;
  models?: { brand_model: string; factory_model?: string | null; id: string }[];
  owner_brand_id: null | string;
  owner_brand_name: null | string;
  purge_after?: null | string;
  trashed_at?: null | string;
  version: number;
}

export interface AuthorizedFileVersion extends FileVersion {
  grant_id: null | string;
}

export interface BatchAttachmentInput {
  description: string;
  display_name: string;
  external_url?: null | string;
  file_version_id?: null | string;
  grant_id?: null | string;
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
  file_id: null | string;
  media_type: null | string;
  original_filename: string;
  version_label: null | string;
  version_no: null | number;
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
  category_id?: null | string;
  display_name: string;
  duplicate_action: 'create_distinct' | 'return_existing';
  model_ids?: string[];
  owner_brand_id?: null | string;
  reuse_file_version_id?: string;
  upload_id: string;
  version_label?: string;
}

interface RegisteredFile {
  file: LibraryFile;
  grant_id: null | string;
  reused_blob: boolean;
  version: FileVersion;
}

export interface FileReference {
  brand_id: string;
  display_name: string;
  file_version_id: string;
  kind: string;
  object_id: string;
  stage: 'current' | 'draft' | 'history';
  source_id: string;
}

export interface FileBrandGrant {
  basis: string;
  brand_id: string;
  brand_name: string;
  id: string;
  reason: null | string;
}

interface FileCategoryInput {
  display_name: string;
  is_active?: boolean;
  sort_order?: number;
}

function filePath(id: string) {
  return `/files/${encodeURIComponent(id)}`;
}

function versionPath(file: string, version: string) {
  return `${filePath(file)}/versions/${encodeURIComponent(version)}`;
}

function revisionHeader(version: number) {
  return { 'If-Match': `"${version}"` };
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

export function fileThumbnailUrl(file: string, version: string) {
  return `/api/v1${versionPath(file, version)}/thumbnail`;
}

export function externalFileUrl(value?: null | string) {
  if (!value?.trim()) return undefined;
  try {
    const url = new URL(value.trim());
    if (url.protocol === 'https:' && !url.username && !url.password)
      return url.href;
  } catch {
    return undefined;
  }
}

export function attachmentContentUrl(
  item: Pick<BatchAttachment, 'external_url' | 'file_id' | 'file_version_id'>,
) {
  return item.file_id && item.file_version_id
    ? fileContentUrl(item.file_id, item.file_version_id)
    : externalFileUrl(item.external_url);
}

export async function activeFileCategories(signal: AbortSignal) {
  const options: { label: string; value: string }[] = [];
  for (let page = 1; ; page++) {
    const result = await libraryApi.categories(signal, true, page);
    options.push(
      ...result.items.map(({ display_name, id }) => ({
        label: display_name,
        value: id,
      })),
    );
    if (!result.items.length || options.length >= result.total) return options;
  }
}

export const libraryApi = {
  addVersion(
    file: string,
    body: { upload_id: string; version_label?: string },
    key: string,
    signal: AbortSignal,
  ) {
    return requestClient.post<RegisteredFile>(
      `${filePath(file)}/versions`,
      body,
      {
        headers: idempotency(key),
        signal,
      },
    );
  },
  batchAttachments(brand: string, batch: string, signal: AbortSignal) {
    return requestClient.get<BatchAttachmentDraft>(
      batchAttachmentsPath(brand, batch),
      {
        signal,
      },
    );
  },
  bulkAttach(
    brand: string,
    batchIds: string[],
    attachments: BatchAttachmentInput[],
  ) {
    return requestClient.post(
      `/brands/${encodeURIComponent(brand)}/batches/attachments/bulk`,
      { batch_ids: batchIds, attachments },
    );
  },
  categories(
    signal: AbortSignal,
    isActive: boolean | null = true,
    page = 1,
    pageSize = 100,
  ) {
    return requestClient.get<CatalogPage<FileCategory>>('/file-categories', {
      params: { is_active: isActive ?? undefined, page, page_size: pageSize },
      signal,
    });
  },
  createCategory(body: FileCategoryInput) {
    return requestClient.post<FileCategory>('/file-categories', body);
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
  detail(id: string, signal: AbortSignal) {
    return requestClient.get<LibraryFile>(filePath(id), { signal });
  },
  grantVersion(
    file: string,
    version: string,
    body: { brand_id: string; reason: string },
  ) {
    return requestClient.post<FileBrandGrant>(
      `${versionPath(file, version)}/grants`,
      body,
    );
  },
  grants(file: string, version: string, signal: AbortSignal) {
    return requestClient.get<{ items: FileBrandGrant[] }>(
      `${versionPath(file, version)}/grants`,
      { signal },
    );
  },
  list(
    params: CatalogQuery & {
      model_id?: string;
      trashed?: boolean;
      use_brand_id?: string;
    },
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<LibraryFile>>('/files', {
      params,
      signal,
    });
  },
  quota(signal: AbortSignal) {
    return requestClient.get<{
      capacity_bytes: number;
      max_batch_bytes: number;
      max_file_bytes: number;
      reserved_bytes: number;
      used_bytes: number;
    }>('/files/quota', { signal });
  },
  references(
    id: string,
    params: { page: number; page_size: number; version_id?: string },
    signal: AbortSignal,
  ) {
    return requestClient.get<
      CatalogPage<FileReference> & {
        counts: Record<FileReference['stage'], number>;
      }
    >(`${filePath(id)}/references`, { params, signal });
  },
  purge(file: string, version: number, fileVersion?: string) {
    const path = fileVersion ? versionPath(file, fileVersion) : filePath(file);
    return requestClient.post(
      `${path}/purge`,
      {},
      { headers: revisionHeader(version) },
    );
  },
  restore(file: string, version: number, fileVersion?: string) {
    const path = fileVersion ? versionPath(file, fileVersion) : filePath(file);
    return requestClient.post(
      `${path}/restore`,
      {},
      { headers: revisionHeader(version) },
    );
  },
  revokeGrant(file: string, version: string, grant: string) {
    return requestClient.delete(
      `${versionPath(file, version)}/grants/${encodeURIComponent(grant)}`,
    );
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
  trash(file: string, version: number, fileVersion?: string) {
    const path = fileVersion ? versionPath(file, fileVersion) : filePath(file);
    return requestClient.delete(path, { headers: revisionHeader(version) });
  },
  updateCategory(id: string, body: FileCategoryInput) {
    return requestClient.request<FileCategory>(
      `/file-categories/${encodeURIComponent(id)}`,
      { method: 'PATCH', data: body },
    );
  },
  updateFile(
    id: string,
    body: {
      category_id: string;
      display_name: string;
      model_ids: string[];
      owner_brand_id?: null | string;
    },
    version: number,
  ) {
    return requestClient.request<LibraryFile>(filePath(id), {
      method: 'PATCH',
      data: body,
      headers: revisionHeader(version),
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
    params: { page: number; trashed?: boolean; use_brand_id?: string },
    signal: AbortSignal,
  ) {
    return requestClient.get<CatalogPage<AuthorizedFileVersion>>(
      `${filePath(file)}/versions`,
      { params: { ...params, page_size: 10 }, signal },
    );
  },
};
