ALTER TABLE public.production_batches
    ADD COLUMN route_slug text COLLATE "C" NOT NULL UNIQUE
    DEFAULT left(replace(gen_random_uuid()::text, '-', ''), 12)
    CHECK (route_slug ~ '^[a-z0-9]{12}$');

CREATE FUNCTION public.protect_batch_route_slug() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '批次短码不可更改' USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER protect_batch_route_slug
    BEFORE UPDATE OF route_slug ON public.production_batches
    FOR EACH ROW WHEN (OLD.route_slug IS DISTINCT FROM NEW.route_slug)
    EXECUTE FUNCTION public.protect_batch_route_slug();

ALTER TABLE public.batch_routes
    DROP CONSTRAINT batch_routes_check,
    ADD CONSTRAINT batch_routes_primary_format CHECK (
        kind <> 'primary' OR (
            issued_query = 'source=qr' AND (
                exact_path ~ '^/battery-info/[a-z0-9]{12}/[a-z0-9]{12}$'
                OR (exact_path ~ '^/battery-info/m-[0-9a-f]{32}/b-[0-9a-f]{32}$'
                    AND right(exact_path, 32) = replace(batch_id::text, '-', ''))
            )
        )
    );

CREATE FUNCTION public.require_short_batch_address() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.production_batches AS b
        JOIN public.model_variants AS v ON v.brand_id = b.brand_id AND v.id = b.variant_id
        WHERE b.brand_id = NEW.brand_id AND b.id = NEW.batch_id
          AND NEW.exact_path = '/battery-info/' || v.route_slug || '/' || b.route_slug
    ) THEN
        RAISE EXCEPTION '新批次地址须使用该颜色和批次的短码'
            USING ERRCODE = '23514', CONSTRAINT = 'batch_routes_short_identity';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER batch_routes_require_short_address
    BEFORE INSERT ON public.batch_routes
    FOR EACH ROW WHEN (NEW.kind = 'primary')
    EXECUTE FUNCTION public.require_short_batch_address();
