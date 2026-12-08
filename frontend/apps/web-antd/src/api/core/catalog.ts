import { requestClient } from '#/api/request';

export interface CatalogPage<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}

export type CatalogStatus = 'active' | 'archived';
export type BatchUsage = 'production' | 'test';
type BatchRouteState = 'reserved' | 'serving' | 'tombstone';
export type CatalogQuery = Record<
  string,
  boolean | number | string | undefined
>;

interface CatalogRecord {
  brand_id: string;
  id: string;
  status: CatalogStatus;
  updated_at: string;
  updated_by: null | string;
  updated_by_name: null | string;
  version: number;
}

export interface CatalogModel extends CatalogRecord {
  brand_code: string;
  brand_model: string;
  brand_name: string;
  color_names?: string[];
  default_subject_id: string;
  factory_model: string;
  import_batch_code?: null | string;
  import_manufacture_month?: null | string;
  model_key: string;
  product_template_id?: null | string;
  product_template_name?: null | string;
  variant_count: number;
}

export interface CatalogVariant extends CatalogRecord {
  batch_count: number;
  color_key: string;
  color_name: string;
  default_subject_id: string;
  model_id: string;
}

type CatalogModelOption = Pick<
  CatalogModel,
  'brand_model' | 'factory_model' | 'id' | 'model_key' | 'status'
>;

type CatalogVariantOption = Pick<
  CatalogVariant,
  'color_key' | 'color_name' | 'id' | 'status'
>;

export interface CatalogOwner {
  id: string;
  display_name: string;
}

export interface BatchBasicInfo {
  approximate_weight?: string;
  battery_category?: string;
  chemistry?: string;
  country_of_origin?: string;
  manufacture_location?: string;
  nominal_energy?: string;
  product_name?: string;
  rated_capacity?: string;
  rated_voltage?: string;
}

export type BatchBasicInfoOverrides = Partial<
  Record<keyof BatchBasicInfo, null | string>
>;

export interface CatalogDraftSource {
  kind:
    | 'brand_template'
    | 'model_default'
    | 'product_template'
    | 'variant_default';
  revision_id: string;
  version: number;
}

export interface CatalogBatchDefaults {
  basic_info: BatchBasicInfo;
  source: CatalogDraftSource | null;
}

export interface CatalogModelDefaults {
  adopted_revision_id: null | string;
  adopted_version: null | number;
  basic_info: BatchBasicInfo;
  subject_id: string;
  version: number;
}

export interface CatalogBatch extends CatalogRecord {
  basic_info: BatchBasicInfo;
  batch_code: null | string;
  brand_model: string;
  color_name: null | string;
  color_names?: string[];
  content_subject_id: string;
  draft_state: 'draft' | 'pending_review' | 'returned';
  draft_version: number;
  factory_model: string;
  manufacture_month: null | string;
  model_id: string;
  owner: CatalogOwner | null;
  owner_id: null | string;
  published_state:
    | 'effective'
    | 'failed'
    | 'publishing'
    | 'unpublished'
    | 'withdrawn';
  route: null | { id: string; state: BatchRouteState; url: string };
  source: CatalogDraftSource | null;
  usage_class: BatchUsage;
  variant_id: null | string;
  variant_ids?: string[];
}

export interface CatalogBatchRoute {
  brand_id: string;
  model_id: string;
  variant_id: string;
  batch_id: string;
  product_label: string;
  color_label: string;
  batch_code: string;
  route_id: null | string;
  canonical_url: null | string;
  qr_url: null | string;
  legacy_urls: string[];
  state: BatchRouteState | 'unassigned';
  publication_id: null | string;
  issued_at: null | string;
  verified_at: null | string;
  verification_status: string;
  version: number;
}

export interface BatchLegacyAlias {
  evidence_ref: string;
  id: string;
  identity_keys: string[];
  original_url: string;
  reason: string;
  registered_at: string;
  status: 'registered';
}

export interface BatchLegacyAliasInput {
  evidence_ref: string;
  identity_keys?: string[];
  legacy_url: string;
  reason: string;
}

export interface BatchLegacyRegistration extends BatchLegacyAlias {
  version: number;
}

export interface ModelWrite {
  brand_model: string;
  factory_model: string;
}

export interface BatchWrite {
  basic_info?: BatchBasicInfo;
  batch_code?: null | string;
  manufacture_month?: null | string;
  new_color_names?: string[];
  owner_id: null | string;
  usage_class: BatchUsage;
  variant_ids?: string[];
}

export interface BatchCreate extends Omit<BatchWrite, 'basic_info'> {
  basic_info?: BatchBasicInfoOverrides;
  expected_source_revision_id?: null | string;
  model_id?: string;
  variant_id?: null | string;
}

function list<T>(path: string, params: CatalogQuery, signal?: AbortSignal) {
  return requestClient.get<CatalogPage<T>>(path, { params, signal });
}

function get<T>(path: string, signal?: AbortSignal) {
  return requestClient.get<T>(path, { signal });
}

function create<T>(path: string, data: object, key: string) {
  return requestClient.post<T>(path, data, {
    headers: { 'Idempotency-Key': key },
  });
}

function update<T>(path: string, data: object, version: number) {
  return requestClient.request<T>(path, {
    data,
    headers: { 'If-Match': `"${version}"` },
    method: 'PATCH',
  });
}

const modelsPath = (brand: string) => `/brands/${brand}/models`;
const modelPath = (brand: string, model: string) =>
  `${modelsPath(brand)}/${model}`;
const modelOptionsPath = (brand: string) => `/brands/${brand}/model-options`;
const variantOptionsPath = (brand: string, model: string) =>
  `${modelOptionsPath(brand)}/${model}/variant-options`;
const variantsPath = (brand: string, model: string) =>
  `${modelPath(brand, model)}/variants`;
const batchesPath = (brand: string) => `/brands/${brand}/batches`;
const batchPath = (brand: string, batch: string) =>
  `${batchesPath(brand)}/${batch}`;

export const catalogApi = {
  allModels(params: CatalogQuery, signal?: AbortSignal) {
    return list<CatalogModel>('/catalog/models', params, signal);
  },
  models(brand: string, params: CatalogQuery, signal?: AbortSignal) {
    return list<CatalogModel>(modelsPath(brand), params, signal);
  },
  model(brand: string, model: string, signal?: AbortSignal) {
    return get<CatalogModel>(modelPath(brand, model), signal);
  },
  modelOptions(brand: string, params: CatalogQuery, signal?: AbortSignal) {
    return list<CatalogModelOption>(modelOptionsPath(brand), params, signal);
  },
  modelOption(brand: string, model: string, signal?: AbortSignal) {
    return get<CatalogModelOption>(
      `${modelOptionsPath(brand)}/${model}`,
      signal,
    );
  },
  copyModel(brand: string, model: string, key: string) {
    return create<CatalogModel>(`${modelPath(brand, model)}/copy`, {}, key);
  },
  async deleteModel(brand: string, model: string, version: number) {
    await requestClient.delete(modelPath(brand, model), {
      headers: { 'If-Match': `"${version}"` },
      responseReturn: 'raw',
    });
  },
  modelDefaults(brand: string, model: string, signal?: AbortSignal) {
    return get<CatalogModelDefaults>(
      `${modelPath(brand, model)}/default-basics`,
      signal,
    );
  },
  updateModelDefaults(
    brand: string,
    model: string,
    basicInfo: BatchBasicInfo,
    version: number,
  ) {
    return update<CatalogModelDefaults>(
      `${modelPath(brand, model)}/default-basics`,
      { basic_info: basicInfo },
      version,
    );
  },
  createModel(
    brand: string,
    data: ModelWrite & {
      color_names?: string[];
      model_key?: string;
      product_template_id?: string;
    },
    key: string,
  ) {
    return create<CatalogModel>(modelsPath(brand), data, key);
  },
  updateModel(brand: string, model: CatalogModel, data: ModelWrite) {
    return update<CatalogModel>(
      modelPath(brand, model.id),
      data,
      model.version,
    );
  },
  variants(
    brand: string,
    model: string,
    params: CatalogQuery,
    signal?: AbortSignal,
  ) {
    return list<CatalogVariant>(variantsPath(brand, model), params, signal);
  },
  variant(brand: string, model: string, variant: string, signal?: AbortSignal) {
    return get<CatalogVariant>(
      `${variantsPath(brand, model)}/${variant}`,
      signal,
    );
  },
  variantOptions(
    brand: string,
    model: string,
    params: CatalogQuery,
    signal?: AbortSignal,
  ) {
    return list<CatalogVariantOption>(
      variantOptionsPath(brand, model),
      params,
      signal,
    );
  },
  variantOption(
    brand: string,
    model: string,
    variant: string,
    signal?: AbortSignal,
  ) {
    return get<CatalogVariantOption>(
      `${variantOptionsPath(brand, model)}/${variant}`,
      signal,
    );
  },
  createVariant(
    brand: string,
    model: string,
    data: { color_key?: string; color_name: string },
    key: string,
  ) {
    return create<CatalogVariant>(variantsPath(brand, model), data, key);
  },
  updateVariant(
    brand: string,
    variant: CatalogVariant,
    data: { color_name: string },
  ) {
    return update<CatalogVariant>(
      `${variantsPath(brand, variant.model_id)}/${variant.id}`,
      data,
      variant.version,
    );
  },
  batches(brand: string, params: CatalogQuery, signal?: AbortSignal) {
    return list<CatalogBatch>(batchesPath(brand), params, signal);
  },
  allBatches(params: CatalogQuery, signal?: AbortSignal) {
    return list<CatalogBatch>('/catalog/batches', params, signal);
  },
  batch(brand: string, batch: string, signal?: AbortSignal) {
    return get<CatalogBatch>(batchPath(brand, batch), signal);
  },
  assignBatchRoute(brand: string, batch: string, signal?: AbortSignal) {
    return requestClient.put<CatalogBatchRoute>(
      `${batchPath(brand, batch)}/route`,
      {},
      { signal },
    );
  },
  batchRoute(brand: string, batch: string, signal?: AbortSignal) {
    return get<CatalogBatchRoute>(`${batchPath(brand, batch)}/route`, signal);
  },
  batchLegacyAliases(
    brand: string,
    batch: string,
    params: CatalogQuery,
    signal?: AbortSignal,
  ) {
    return list<BatchLegacyAlias>(
      `${batchPath(brand, batch)}/route/aliases`,
      params,
      signal,
    );
  },
  registerBatchLegacyAlias(
    brand: string,
    batch: string,
    data: BatchLegacyAliasInput,
    version: number,
    key: string,
    signal?: AbortSignal,
  ) {
    return requestClient.post<BatchLegacyRegistration>(
      `${batchPath(brand, batch)}/route/aliases`,
      data,
      {
        headers: {
          'Idempotency-Key': key,
          'If-Match': `"${version}"`,
        },
        signal,
      },
    );
  },
  batchDefaults(
    brand: string,
    model: string,
    variant: string | undefined,
    signal?: AbortSignal,
  ) {
    const source = variant
      ? `${variantsPath(brand, model)}/${variant}`
      : modelPath(brand, model);
    return get<CatalogBatchDefaults>(`${source}/batch-defaults`, signal);
  },
  createBatch(brand: string, data: BatchCreate, key: string) {
    return create<CatalogBatch>(batchesPath(brand), data, key);
  },
  createModelBatches(
    brand: string,
    model: string,
    batches: BatchWrite[],
    key: string,
  ) {
    return create<{ items: CatalogBatch[] }>(
      `${modelPath(brand, model)}/batches`,
      { batches },
      key,
    );
  },
  updateBatch(brand: string, batch: CatalogBatch, data: BatchWrite) {
    return update<CatalogBatch>(
      `${batchesPath(brand)}/${batch.id}`,
      data,
      batch.version,
    );
  },
  owners(params: CatalogQuery, signal?: AbortSignal) {
    return list<CatalogOwner>('/catalog/owners', params, signal);
  },
};
