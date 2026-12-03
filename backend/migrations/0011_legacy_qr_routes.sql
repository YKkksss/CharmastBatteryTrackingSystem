CREATE TABLE public.legacy_qr_routes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    domain_id uuid NOT NULL,
    host text NOT NULL,
    batch_id uuid NOT NULL,
    route_id uuid NOT NULL,
    original_url text COLLATE "C" NOT NULL UNIQUE CHECK (octet_length(original_url) BETWEEN 1 AND 2048),
    exact_path text COLLATE "C" NOT NULL CHECK (octet_length(exact_path) BETWEEN 2 AND 2048 AND exact_path LIKE '/%'),
    path_key text COLLATE "C" NOT NULL CHECK (octet_length(path_key) BETWEEN 2 AND 2048 AND path_key LIKE '/%'),
    identity_keys text[] COLLATE "C" NOT NULL DEFAULT '{}' CHECK (cardinality(identity_keys) <= 16 AND array_position(identity_keys, NULL) IS NULL),
    identity_query text COLLATE "C" NOT NULL DEFAULT '' CHECK (octet_length(identity_query) <= 2048),
    evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 1 AND 200),
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
    confirmed_by uuid NOT NULL REFERENCES public.app_users (id),
    request_key text COLLATE "C" NOT NULL CHECK (request_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    request_digest text COLLATE "C" NOT NULL CHECK (request_digest ~ '^[0-9a-f]{64}$'),
    registered_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (brand_id, domain_id, host) REFERENCES public.brand_domains (brand_id, id, host),
    FOREIGN KEY (brand_id, batch_id, route_id) REFERENCES public.batch_routes (brand_id, batch_id, id),
    UNIQUE (confirmed_by, brand_id, batch_id, request_key),
    CHECK ((cardinality(identity_keys) = 0) = (identity_query = ''))
);

CREATE INDEX legacy_qr_routes_path_idx ON public.legacy_qr_routes (domain_id, path_key);
CREATE INDEX legacy_qr_routes_batch_idx ON public.legacy_qr_routes (brand_id, batch_id, registered_at DESC, id);

CREATE FUNCTION public.guard_legacy_qr_route() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION '已登记的历史码必须保留原地址和归属' USING ERRCODE = '23514';
    END IF;

    PERFORM id FROM public.brand_domains WHERE id = NEW.domain_id FOR NO KEY UPDATE;

    IF NOT EXISTS (
        SELECT 1 FROM public.batch_routes WHERE brand_id = NEW.brand_id AND batch_id = NEW.batch_id
          AND id = NEW.route_id AND kind = 'primary'
    ) THEN
        RAISE EXCEPTION '历史地址须指向同品牌同批次的主路由' USING ERRCODE = '23514';
    END IF;

    IF EXISTS (
        SELECT 1 FROM public.batch_routes WHERE domain_id = NEW.domain_id AND exact_path = NEW.path_key
          AND batch_id <> NEW.batch_id
    ) OR EXISTS (
        SELECT 1 FROM public.legacy_qr_routes WHERE domain_id = NEW.domain_id AND path_key = NEW.path_key
          AND (identity_keys <> NEW.identity_keys OR (identity_query = NEW.identity_query AND batch_id <> NEW.batch_id))
    ) THEN
        RAISE EXCEPTION '历史路径或身份参数已登记到冲突的路由'
            USING ERRCODE = '23514', CONSTRAINT = 'legacy_qr_route_conflict';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER legacy_qr_routes_guard BEFORE INSERT OR UPDATE OR DELETE ON public.legacy_qr_routes
FOR EACH ROW EXECUTE FUNCTION public.guard_legacy_qr_route();

CREATE FUNCTION public.guard_primary_batch_route() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM id FROM public.brand_domains WHERE id = NEW.domain_id FOR NO KEY UPDATE;

    IF EXISTS (
        SELECT 1 FROM public.legacy_qr_routes WHERE domain_id = NEW.domain_id AND path_key = NEW.exact_path
          AND batch_id <> NEW.batch_id
    ) THEN
        RAISE EXCEPTION '主路由不能占用其他批次的历史路径'
            USING ERRCODE = '23514', CONSTRAINT = 'batch_route_legacy_conflict';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER batch_routes_guard_legacy BEFORE INSERT ON public.batch_routes
FOR EACH ROW WHEN (NEW.kind = 'primary') EXECUTE FUNCTION public.guard_primary_batch_route();
