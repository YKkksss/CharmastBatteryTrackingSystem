import { requestClient } from '#/api/request';

interface BrandWorkspace {
  id: string;
  code: string;
  internal_name: string;
  status: 'active' | 'archived';
  description: null | string;
  public_name: null | string;
  draft_logo_file_id: null | string;
  primary_domain: null | string;
  planned_domain: null | string;
  domain_state: null | 'failed' | 'pending' | 'retired' | 'verified';
  default_template_subject_id: null | string;
  version: number;
  updated_at: string;
}

interface BrandProfileDraft {
  logo_file_id: null | string;
  official_website_url: null | string;
  primary_color: null | string;
  public_name: null | string;
  version: number;
}

interface BrandLogoInput {
  content_type:
    | 'image/avif'
    | 'image/bmp'
    | 'image/gif'
    | 'image/jpeg'
    | 'image/png'
    | 'image/svg+xml'
    | 'image/tiff'
    | 'image/webp'
    | 'image/x-icon';
  data: string;
}

interface BrandSettingsInput {
  description: null | string;
  internal_name?: string;
  logo?: BrandLogoInput;
  profile: {
    logo_file_id?: null;
    official_website_url: null | string;
    primary_color: null | string;
    public_name: string;
  };
}

type BrandReference = Pick<
  BrandWorkspace,
  'code' | 'id' | 'internal_name' | 'primary_domain' | 'public_name' | 'status'
>;

interface BrandWorkspacePage<T = BrandWorkspace> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}

function getBrandsApi(page: number, signal: AbortSignal) {
  return requestClient.get<BrandWorkspacePage>('/brands', {
    params: { page, page_size: 100 },
    signal,
  });
}

function getBrandApi(id: string, signal?: AbortSignal) {
  return requestClient.get<BrandWorkspace>(
    `/brands/${encodeURIComponent(id)}`,
    { signal },
  );
}

function getBrandOptionsApi(page: number, signal: AbortSignal) {
  return requestClient.get<BrandWorkspacePage<BrandReference>>(
    '/catalog/brand-options',
    { params: { page, page_size: 100 }, signal },
  );
}

function getBrandOptionApi(id: string, signal?: AbortSignal) {
  return requestClient.get<BrandReference>(
    `/catalog/brand-options/${encodeURIComponent(id)}`,
    { signal },
  );
}

function createBrandSettingsApi(
  values: BrandSettingsInput & { code: string },
  key: string,
) {
  return requestClient.post<BrandWorkspace>('/brands/settings', values, {
    headers: { 'Idempotency-Key': key },
  });
}

function deleteBrandApi(id: string, version: number) {
  return requestClient.delete<{ deleted: true; id: string }>(
    `/brands/${encodeURIComponent(id)}`,
    { headers: { 'If-Match': `"${version}"` } },
  );
}

function updateBrandSettingsApi(
  id: string,
  values: BrandSettingsInput & {
    profile_version: number;
    workspace_version: number;
  },
) {
  return requestClient.put<BrandWorkspace>(`/brands/${id}/settings`, values);
}

function getBrandProfileApi(id: string, signal?: AbortSignal) {
  return requestClient.get<BrandProfileDraft>(`/brands/${id}/profile-draft`, {
    signal,
  });
}

function updateBrandProfileApi(
  id: string,
  values: BrandSettingsInput['profile'],
  version: number,
) {
  return requestClient.request<BrandProfileDraft>(
    `/brands/${id}/profile-draft`,
    {
      data: values,
      headers: { 'If-Match': `"${version}"` },
      method: 'PATCH',
    },
  );
}

function uploadBrandProfileLogo(
  id: string,
  { content_type, data }: BrandLogoInput,
  version: number,
) {
  const image = Uint8Array.from(atob(data), (character) =>
    character.charCodeAt(0),
  );
  return requestClient.put<BrandProfileDraft>(
    `/brands/${id}/profile-draft/logo`,
    new Blob([image], { type: content_type }),
    {
      headers: { 'Content-Type': content_type, 'If-Match': `"${version}"` },
    },
  );
}

function brandLogoUrl(id: string, fileId: string) {
  const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
  return `${base}/brands/${id}/profile-draft/logo-files/${fileId}`;
}

export {
  brandLogoUrl,
  createBrandSettingsApi,
  deleteBrandApi,
  getBrandApi,
  getBrandOptionApi,
  getBrandOptionsApi,
  getBrandProfileApi,
  getBrandsApi,
  updateBrandProfileApi,
  updateBrandSettingsApi,
  uploadBrandProfileLogo,
};
export type {
  BrandLogoInput,
  BrandProfileDraft,
  BrandReference,
  BrandSettingsInput,
  BrandWorkspace,
};
