ALTER TABLE public.batch_routes DROP CONSTRAINT batch_routes_primary_format;

ALTER TABLE public.batch_routes ADD CONSTRAINT batch_routes_primary_format CHECK (
    kind <> 'primary' OR (
        issued_query = 'source=qr'
        AND exact_path ~ '^/battery-info/([A-Za-z0-9._~-]|%[A-F0-9]{2})+/([A-Za-z0-9._~-]|%[A-F0-9]{2})+$'
        AND split_part(exact_path, '/', 3) NOT IN ('.', '..')
        AND split_part(exact_path, '/', 4) NOT IN ('.', '..')
    )
);

CREATE FUNCTION public.encode_batch_path_segment(value text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT string_agg(
        CASE WHEN octet BETWEEN 48 AND 57 OR octet BETWEEN 65 AND 90 OR octet BETWEEN 97 AND 122
                  OR octet IN (45, 46, 95, 126)
            THEN chr(octet)
            ELSE '%' || upper(lpad(to_hex(octet), 2, '0'))
        END, '' ORDER BY position
    )
    FROM (SELECT convert_to(value, 'UTF8') AS bytes) AS input
    CROSS JOIN LATERAL generate_series(0, octet_length(bytes) - 1) AS positions(position)
    CROSS JOIN LATERAL (SELECT get_byte(bytes, position) AS octet) AS encoded;
$$;

CREATE FUNCTION public.require_named_batch_address() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.production_batches AS b
        JOIN public.product_models AS m ON m.brand_id = b.brand_id AND m.id = b.model_id
        WHERE b.brand_id = NEW.brand_id AND b.id = NEW.batch_id AND NOT b.legacy_model_duplicate
          AND m.brand_model !~ '(^|[/\\])[.]{1,2}($|[/\\])'
          AND b.batch_code !~ '(^|[/\\])[.]{1,2}($|[/\\])'
          AND NEW.exact_path = '/battery-info/' || public.encode_batch_path_segment(m.brand_model)
                              || '/' || public.encode_batch_path_segment(b.batch_code)
    ) THEN
        RAISE EXCEPTION '新批次地址须使用该品牌型号和实际批号'
            USING ERRCODE = '23514', CONSTRAINT = 'batch_routes_named_identity';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER batch_routes_require_short_address ON public.batch_routes;
DROP FUNCTION public.require_short_batch_address();

CREATE TRIGGER batch_routes_require_named_address
    BEFORE INSERT ON public.batch_routes
    FOR EACH ROW WHEN (NEW.kind = 'primary') EXECUTE FUNCTION public.require_named_batch_address();


CREATE FUNCTION public.encode_legacy_batch_path(path_key text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT '/battery-info/' || public.encode_batch_path_segment(parts[1])
                            || '/' || public.encode_batch_path_segment(parts[2])
    FROM regexp_match(path_key, '^/battery-info/([^/]+)/([^/]+)$') AS parts;
$$;

CREATE OR REPLACE FUNCTION public.guard_legacy_qr_route() RETURNS trigger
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
        SELECT 1 FROM public.batch_routes WHERE domain_id = NEW.domain_id AND (exact_path = NEW.path_key OR exact_path = public.encode_legacy_batch_path(NEW.path_key))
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

CREATE OR REPLACE FUNCTION public.guard_primary_batch_route() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM id FROM public.brand_domains WHERE id = NEW.domain_id FOR NO KEY UPDATE;

    IF EXISTS (
        SELECT 1 FROM public.legacy_qr_routes WHERE domain_id = NEW.domain_id AND (path_key = NEW.exact_path OR public.encode_legacy_batch_path(path_key) = NEW.exact_path)
          AND batch_id <> NEW.batch_id
    ) THEN
        RAISE EXCEPTION '主路由不能占用其他批次的历史路径'
            USING ERRCODE = '23514', CONSTRAINT = 'batch_route_legacy_conflict';
    END IF;

    RETURN NEW;
END;
$$;
