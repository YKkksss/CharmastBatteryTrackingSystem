ALTER TABLE public.production_batches
    ADD COLUMN model_id uuid,
    ADD COLUMN legacy_model_duplicate boolean NOT NULL DEFAULT false,
    ALTER COLUMN variant_id DROP NOT NULL,
    ALTER COLUMN route_slug DROP NOT NULL,
    ALTER COLUMN route_slug DROP DEFAULT;

UPDATE public.production_batches AS b
SET model_id = v.model_id
FROM public.model_variants AS v
WHERE v.brand_id = b.brand_id AND v.id = b.variant_id;

ALTER TABLE public.production_batches
    ALTER COLUMN model_id SET NOT NULL,
    ADD FOREIGN KEY (brand_id, model_id) REFERENCES public.product_models (brand_id, id),
    ADD FOREIGN KEY (brand_id, model_id, variant_id) REFERENCES public.model_variants (brand_id, model_id, id);

WITH ordered AS (
    SELECT b.id, row_number() OVER (
        PARTITION BY b.brand_id, b.model_id, b.normalized_batch_code
        ORDER BY (r.issued_at IS NOT NULL OR r.preprinted_at IS NOT NULL OR EXISTS (
                     SELECT 1 FROM public.legacy_qr_routes AS l
                     WHERE l.brand_id = b.brand_id AND l.batch_id = b.id
                 )) DESC, (r.id IS NOT NULL) DESC, b.created_at, b.id
    ) AS position
    FROM public.production_batches AS b
    LEFT JOIN public.batch_routes AS r ON r.brand_id = b.brand_id AND r.batch_id = b.id AND r.kind = 'primary'
    WHERE b.status <> 'deleted_test'
)
UPDATE public.production_batches AS b
SET legacy_model_duplicate = true
FROM ordered WHERE ordered.id = b.id AND ordered.position > 1;

DROP INDEX public.production_batches_identity_idx;

CREATE UNIQUE INDEX production_batches_identity_idx
    ON public.production_batches (brand_id, model_id, normalized_batch_code)
    WHERE status <> 'deleted_test' AND NOT legacy_model_duplicate;

CREATE INDEX production_batches_legacy_identity_idx
    ON public.production_batches (brand_id, model_id, normalized_batch_code)
    WHERE status <> 'deleted_test' AND legacy_model_duplicate;

CREATE INDEX production_batches_brand_model_idx
    ON public.production_batches (brand_id, model_id);

CREATE FUNCTION public.guard_model_batch_identity() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF (OLD.brand_id, OLD.model_id, OLD.legacy_model_duplicate)
           IS DISTINCT FROM (NEW.brand_id, NEW.model_id, NEW.legacy_model_duplicate) THEN
            RAISE EXCEPTION '批次的型号归属及历史身份不可更改' USING ERRCODE = '23514';
        END IF;
        IF NEW.normalized_batch_code = OLD.normalized_batch_code
           AND (OLD.status <> 'deleted_test' OR NEW.status = 'deleted_test') THEN
            RETURN NEW;
        END IF;
        NEW.legacy_model_duplicate := false;
    ELSE
        IF NEW.legacy_model_duplicate THEN
            RAISE EXCEPTION '新批次不能标记为历史重复批次' USING ERRCODE = '23514';
        END IF;
        IF NEW.model_id IS NULL AND NEW.variant_id IS NOT NULL THEN
            SELECT model_id INTO NEW.model_id FROM public.model_variants
            WHERE brand_id = NEW.brand_id AND id = NEW.variant_id;
        END IF;
    END IF;

    IF NEW.status <> 'deleted_test' AND EXISTS (
        SELECT 1 FROM public.production_batches AS b
        WHERE b.brand_id = NEW.brand_id AND b.model_id = NEW.model_id
          AND b.normalized_batch_code = NEW.normalized_batch_code AND b.status <> 'deleted_test'
          AND b.legacy_model_duplicate AND b.id <> NEW.id
    ) THEN
        RAISE EXCEPTION '该型号已登记相同的实际批号'
            USING ERRCODE = '23505', CONSTRAINT = 'production_batches_identity_idx';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER production_batches_guard_model_identity
    BEFORE INSERT OR UPDATE OF brand_id, model_id, legacy_model_duplicate, normalized_batch_code, status
    ON public.production_batches FOR EACH ROW
    EXECUTE FUNCTION public.guard_model_batch_identity();

ALTER TABLE public.bulk_rows
    DROP CONSTRAINT bulk_rows_check,
    ADD CONSTRAINT bulk_rows_variant_requires_model CHECK (variant_id IS NULL OR model_id IS NOT NULL),
    ADD FOREIGN KEY (brand_id, model_id) REFERENCES public.product_models (brand_id, id);
