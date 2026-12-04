import { requestClient } from '#/api/request';

interface BrandWorkspace {
  id: string;
  code: string;
  internal_name: string;
  status: 'active' | 'archived';
  description: null | string;
  public_name: null | string;
  primary_domain: null | string;
  planned_domain: null | string;
  domain_state: null | 'failed' | 'pending' | 'retired' | 'verified';
  default_template_subject_id: null | string;
  version: number;
  updated_at: string;
}

interface BrandWorkspaceWrite {
  description: null | string;
  internal_name: string;
}

interface BrandProfileDraft {
  logo_file_id: null | string;
  official_website_url: null | string;
  primary_color: null | string;
  public_name: null | string;
  version: number;
}

type BrandProfileWrite = Partial<Omit<BrandProfileDraft, 'version'>>;

interface BrandWorkspacePage {
  items: BrandWorkspace[];
  page: number;
  page_size: number;
  total: number;
}

function versionHeaders(version: number) {
  return { 'If-Match': `"${version}"` };
}

function getBrandsApi(page: number, signal: AbortSignal) {
  return requestClient.get<BrandWorkspacePage>('/brands', {
    params: { page, page_size: 100 },
    signal,
  });
}

function getBrandApi(id: string, signal?: AbortSignal) {
  return requestClient.get<BrandWorkspace>(`/brands/${encodeURIComponent(id)}`, { signal });
}

function createBrandApi(
  values: BrandWorkspaceWrite & { code: string },
  key: string,
) {
  return requestClient.post<BrandWorkspace>('/brands', values, {
    headers: { 'Idempotency-Key': key },
  });
}

function updateBrandApi(
  id: string,
  values: BrandWorkspaceWrite,
  version: number,
) {
  return requestClient.request<BrandWorkspace>(`/brands/${id}`, {
    data: values,
    headers: versionHeaders(version),
    method: 'PATCH',
  });
}

function getBrandProfileApi(id: string, signal?: AbortSignal) {
  return requestClient.get<BrandProfileDraft>(`/brands/${id}/profile-draft`, {
    signal,
  });
}

function updateBrandProfileApi(
  id: string,
  values: BrandProfileWrite,
  version: number,
) {
  return requestClient.request<BrandProfileDraft>(
    `/brands/${id}/profile-draft`,
    {
      data: values,
      headers: versionHeaders(version),
      method: 'PATCH',
    },
  );
}

function uploadBrandLogoApi(id: string, file: File, version: number) {
  return requestClient.put<BrandProfileDraft>(
    `/brands/${id}/profile-draft/logo`,
    file,
    {
      headers: { ...versionHeaders(version), 'Content-Type': file.type },
    },
  );
}

function brandLogoUrl(id: string, fileId: string) {
  const base = (requestClient.getBaseUrl() || '/api/v1').replace(/\/+$/, '');
  return `${base}/brands/${id}/profile-draft/logo-files/${fileId}`;
}

export {
  brandLogoUrl,
  createBrandApi,
  getBrandApi,
  getBrandProfileApi,
  getBrandsApi,
  updateBrandApi,
  updateBrandProfileApi,
  uploadBrandLogoApi,
};
export type { BrandProfileDraft, BrandWorkspace };
