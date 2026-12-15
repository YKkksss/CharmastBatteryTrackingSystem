CREATE TABLE public.model_qr_codes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    model_id uuid NOT NULL,
    domain_id uuid NOT NULL,
    token text NOT NULL UNIQUE CHECK (token ~ '^[a-f0-9]{32}$'),
    host text NOT NULL,
    path text NOT NULL CHECK (path = '/battery-info/utopia/m-' || replace(model_id::text, '-', '')),
    url text NOT NULL UNIQUE CHECK (url = 'https://' || host || path || '?qr=' || token),
    created_by uuid NOT NULL REFERENCES public.app_users (id),
    request_key text NOT NULL,
    job_id uuid REFERENCES public.background_jobs (id),
    published_at timestamptz,
    published_version bigint CHECK (published_version > 0),
    published_release_id uuid,
    deleted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (brand_id, model_id) REFERENCES public.product_models (brand_id, id),
    FOREIGN KEY (brand_id, domain_id, host) REFERENCES public.brand_domains (brand_id, id, host),
    UNIQUE (brand_id, model_id, created_by, request_key)
);

CREATE INDEX model_qr_codes_model_idx
    ON public.model_qr_codes (brand_id, model_id, created_at DESC, id) WHERE deleted_at IS NULL;

CREATE TABLE public.model_qr_pages (
    qr_id uuid PRIMARY KEY REFERENCES public.model_qr_codes (id),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    source_data jsonb NOT NULL CHECK (jsonb_typeof(source_data) = 'object'),
    source_locale text NOT NULL,
    updated_by uuid NOT NULL REFERENCES public.app_users (id),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION public.preserve_model_qr_address() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '已分配的二维码地址须保留占用' USING ERRCODE = '23514';
    END IF;
    IF (OLD.id, OLD.brand_id, OLD.model_id, OLD.domain_id, OLD.host, OLD.path, OLD.token, OLD.url)
       IS DISTINCT FROM (NEW.id, NEW.brand_id, NEW.model_id, NEW.domain_id, NEW.host, NEW.path, NEW.token, NEW.url)
       OR (OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS DISTINCT FROM OLD.deleted_at) THEN
        RAISE EXCEPTION '已分配的二维码地址不可更改' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER model_qr_address_guard BEFORE UPDATE OR DELETE ON public.model_qr_codes
FOR EACH ROW EXECUTE FUNCTION public.preserve_model_qr_address();

CREATE FUNCTION public.prevent_issued_model_removal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.model_qr_codes WHERE model_id = OLD.id AND deleted_at IS NULL) THEN
        RAISE EXCEPTION '请先删除型号下的二维码' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER model_guard_qr_codes BEFORE UPDATE OF deleted_at ON public.product_models
FOR EACH ROW EXECUTE FUNCTION public.prevent_issued_model_removal();
