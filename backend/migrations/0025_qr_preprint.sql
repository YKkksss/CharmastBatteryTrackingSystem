ALTER TABLE public.batch_routes
    ADD COLUMN preprinted_at timestamptz,
    ADD CONSTRAINT batch_routes_preprint_state CHECK (
        preprinted_at IS NULL OR (kind = 'primary' AND state <> 'tombstone')
    );

CREATE FUNCTION public.protect_batch_preprint() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.preprinted_at IS NOT NULL THEN
        RAISE EXCEPTION '印刷码生成时间必须保留' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER batch_routes_preserve_preprint
    BEFORE UPDATE OF preprinted_at ON public.batch_routes
    FOR EACH ROW WHEN (OLD.preprinted_at IS DISTINCT FROM NEW.preprinted_at)
    EXECUTE FUNCTION public.protect_batch_preprint();

CREATE OR REPLACE FUNCTION public.test_batch_delete_eligibility(target_brand uuid, target_batch uuid, usage text)
RETURNS TABLE (blocker text, has_reserved_address boolean)
LANGUAGE sql STABLE AS $$
    SELECT CASE
        WHEN usage <> 'test' THEN 'production_batch'
        WHEN COALESCE(bool_or(ever_served OR state IN ('serving', 'tombstone')), false) THEN 'published_batch'
        WHEN COALESCE(bool_or(issued_at IS NOT NULL OR preprinted_at IS NOT NULL), false) THEN 'issued_qr'
        WHEN EXISTS (
            SELECT 1 FROM public.legacy_qr_routes
            WHERE brand_id = target_brand AND batch_id = target_batch
        ) THEN 'legacy_address'
    END, COALESCE(bool_or(state = 'reserved'), false)
    FROM public.batch_routes
    WHERE brand_id = target_brand AND batch_id = target_batch;
$$;
