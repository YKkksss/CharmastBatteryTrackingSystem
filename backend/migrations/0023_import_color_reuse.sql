ALTER TABLE public.product_models
    DROP CONSTRAINT product_models_import_batch_check,
    ADD CONSTRAINT product_models_import_code_check CHECK (length(import_batch_code) BETWEEN 1 AND 120),
    ADD CONSTRAINT product_models_import_month_check CHECK (
        EXTRACT(DAY FROM import_manufacture_month) = 1
        AND EXTRACT(YEAR FROM import_manufacture_month) BETWEEN 1 AND 9999
    );

ALTER TABLE public.model_variants
    ADD COLUMN route_slug text COLLATE "C" NOT NULL UNIQUE
    DEFAULT left(replace(gen_random_uuid()::text, '-', ''), 12)
    CHECK (route_slug ~ '^[a-z0-9]{12}$');

CREATE FUNCTION public.protect_variant_route_slug() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '颜色短码不可更改';
END;
$$;

CREATE TRIGGER protect_variant_route_slug
    BEFORE UPDATE OF route_slug ON public.model_variants
    FOR EACH ROW WHEN (OLD.route_slug IS DISTINCT FROM NEW.route_slug)
    EXECUTE FUNCTION public.protect_variant_route_slug();
