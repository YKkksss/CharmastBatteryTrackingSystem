CREATE TABLE public.product_models (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    model_key text COLLATE "C" NOT NULL CHECK (model_key ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$'),
    factory_model text NOT NULL CHECK (length(factory_model) BETWEEN 1 AND 120),
    brand_model text NOT NULL CHECK (length(brand_model) BETWEEN 1 AND 120),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0),
    updated_by uuid NOT NULL REFERENCES public.app_users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (brand_id, id),
    UNIQUE (brand_id, model_key)
);

CREATE INDEX product_models_brand_updated_idx
    ON public.product_models (brand_id, updated_at DESC, id);

CREATE TABLE public.model_variants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    model_id uuid NOT NULL,
    color_key text COLLATE "C" NOT NULL CHECK (color_key ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$'),
    color_name text NOT NULL CHECK (length(color_name) BETWEEN 1 AND 120),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0),
    updated_by uuid NOT NULL REFERENCES public.app_users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (brand_id, model_id) REFERENCES public.product_models (brand_id, id),
    UNIQUE (brand_id, id),
    UNIQUE (brand_id, model_id, id),
    UNIQUE (brand_id, model_id, color_key)
);

CREATE INDEX model_variants_model_updated_idx
    ON public.model_variants (brand_id, model_id, updated_at DESC, id);

CREATE TABLE public.production_batches (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    variant_id uuid NOT NULL,
    manufacture_month date NOT NULL CHECK (EXTRACT(DAY FROM manufacture_month) = 1 AND EXTRACT(YEAR FROM manufacture_month) BETWEEN 1 AND 9999),
    usage_class text NOT NULL CHECK (usage_class IN ('test', 'production')),
    batch_code text NOT NULL CHECK (length(batch_code) BETWEEN 1 AND 120 AND batch_code COLLATE "C" !~ '(^[[:space:]]|[[:space:]]$|[[:cntrl:]])'),
    normalized_batch_code text COLLATE "C" NOT NULL CHECK (length(normalized_batch_code) BETWEEN 1 AND 120),
    owner_id uuid REFERENCES public.app_users (id),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived', 'deleted_test')),
    lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0),
    created_by uuid NOT NULL REFERENCES public.app_users (id),
    updated_by uuid NOT NULL REFERENCES public.app_users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (brand_id, variant_id) REFERENCES public.model_variants (brand_id, id),
    UNIQUE (brand_id, id)
);

CREATE UNIQUE INDEX production_batches_identity_idx
    ON public.production_batches (brand_id, variant_id, manufacture_month, normalized_batch_code)
    WHERE status <> 'deleted_test';

CREATE INDEX production_batches_brand_updated_idx
    ON public.production_batches (brand_id, updated_at DESC, id);
CREATE INDEX production_batches_brand_month_idx
    ON public.production_batches (brand_id, manufacture_month DESC, id);
CREATE INDEX production_batches_brand_owner_idx
    ON public.production_batches (brand_id, owner_id);
CREATE INDEX production_batches_brand_variant_idx
    ON public.production_batches (brand_id, variant_id);

ALTER TABLE public.content_subjects
    DROP CONSTRAINT content_subjects_subject_kind_check,
    ADD COLUMN model_id uuid,
    ADD COLUMN variant_id uuid,
    ADD COLUMN batch_id uuid,
    ADD UNIQUE (brand_id, id, batch_id),
    ADD FOREIGN KEY (brand_id, model_id) REFERENCES public.product_models (brand_id, id),
    ADD FOREIGN KEY (brand_id, variant_id) REFERENCES public.model_variants (brand_id, id),
    ADD FOREIGN KEY (brand_id, batch_id) REFERENCES public.production_batches (brand_id, id),
    ADD CONSTRAINT content_subjects_owner_check CHECK (
        (subject_kind = 'brand_template' AND num_nonnulls(model_id, variant_id, batch_id) = 0)
        OR (subject_kind = 'model_default' AND model_id IS NOT NULL AND num_nonnulls(variant_id, batch_id) = 0)
        OR (subject_kind = 'variant_default' AND variant_id IS NOT NULL AND num_nonnulls(model_id, batch_id) = 0)
        OR (subject_kind = 'batch' AND batch_id IS NOT NULL AND num_nonnulls(model_id, variant_id) = 0 AND effective_revision_id IS NULL)
    );

CREATE UNIQUE INDEX content_subjects_model_owner_idx
    ON public.content_subjects (brand_id, model_id) WHERE model_id IS NOT NULL;
CREATE UNIQUE INDEX content_subjects_variant_owner_idx
    ON public.content_subjects (brand_id, variant_id) WHERE variant_id IS NOT NULL;
CREATE UNIQUE INDEX content_subjects_batch_owner_idx
    ON public.content_subjects (brand_id, batch_id) WHERE batch_id IS NOT NULL;

ALTER TABLE public.content_revisions
    ADD COLUMN template_revision_id uuid,
    ADD COLUMN model_source_revision_id uuid,
    ADD COLUMN variant_source_revision_id uuid,
    ADD FOREIGN KEY (brand_id, template_revision_id) REFERENCES public.content_revisions (brand_id, id),
    ADD FOREIGN KEY (brand_id, model_source_revision_id) REFERENCES public.content_revisions (brand_id, id),
    ADD FOREIGN KEY (brand_id, variant_source_revision_id) REFERENCES public.content_revisions (brand_id, id);

CREATE TABLE public.catalog_create_requests (
    actor_id uuid NOT NULL REFERENCES public.app_users (id),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    request_key text COLLATE "C" NOT NULL CHECK (request_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    response_data jsonb NOT NULL CHECK (jsonb_typeof(response_data) = 'object'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (actor_id, brand_id, request_key)
);
