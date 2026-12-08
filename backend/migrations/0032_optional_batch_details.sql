ALTER TABLE public.production_batches
    ADD COLUMN model_id uuid,
    ALTER COLUMN variant_id DROP NOT NULL,
    ALTER COLUMN batch_code DROP NOT NULL,
    ALTER COLUMN normalized_batch_code DROP NOT NULL,
    ALTER COLUMN manufacture_month DROP NOT NULL,
    ADD CONSTRAINT production_batches_code_null_pair CHECK ((batch_code IS NULL) = (normalized_batch_code IS NULL));

UPDATE public.production_batches AS batch
SET model_id = color.model_id
FROM public.model_variants AS color
WHERE color.brand_id = batch.brand_id AND color.id = batch.variant_id;

ALTER TABLE public.production_batches
    ALTER COLUMN model_id SET NOT NULL,
    ADD FOREIGN KEY (brand_id, model_id) REFERENCES public.product_models (brand_id, id),
    ADD FOREIGN KEY (brand_id, model_id, variant_id) REFERENCES public.model_variants (brand_id, model_id, id),
    ADD UNIQUE (brand_id, model_id, id);

CREATE INDEX production_batches_brand_model_idx
    ON public.production_batches (brand_id, model_id, normalized_batch_code);

CREATE UNIQUE INDEX production_batches_model_identity_idx
    ON public.production_batches (brand_id, model_id, normalized_batch_code)
    WHERE status <> 'deleted_test' AND variant_id IS NULL;

CREATE FUNCTION public.guard_batch_model_scope() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.model_id IS NULL AND NEW.variant_id IS NOT NULL THEN
        SELECT model_id INTO NEW.model_id FROM public.model_variants
        WHERE brand_id = NEW.brand_id AND id = NEW.variant_id;
    END IF;

    IF NEW.normalized_batch_code IS NULL OR NEW.status = 'deleted_test' THEN
        RETURN NEW;
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended('batch-codes:' || NEW.brand_id::text || ':' || NEW.model_id::text, 0));
    IF EXISTS (
        SELECT 1 FROM public.production_batches batch
        WHERE batch.brand_id = NEW.brand_id AND batch.model_id = NEW.model_id
          AND batch.normalized_batch_code = NEW.normalized_batch_code AND batch.status <> 'deleted_test'
          AND batch.id <> NEW.id AND (NEW.variant_id IS NULL OR batch.variant_id IS NULL)
    ) THEN
        RAISE EXCEPTION '该型号已登记相同的实际批号'
            USING ERRCODE = '23505', CONSTRAINT = 'production_batches_model_identity_idx';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER production_batches_guard_model_scope
    BEFORE INSERT OR UPDATE OF brand_id, model_id, variant_id, normalized_batch_code, status
    ON public.production_batches FOR EACH ROW EXECUTE FUNCTION public.guard_batch_model_scope();

CREATE TABLE public.production_batch_colors (
    brand_id uuid NOT NULL,
    model_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    variant_id uuid NOT NULL,
    PRIMARY KEY (brand_id, batch_id, variant_id),
    FOREIGN KEY (brand_id, model_id, batch_id) REFERENCES public.production_batches (brand_id, model_id, id),
    FOREIGN KEY (brand_id, model_id, variant_id) REFERENCES public.model_variants (brand_id, model_id, id)
);

CREATE INDEX production_batch_colors_variant_idx
    ON public.production_batch_colors (brand_id, variant_id, batch_id);

INSERT INTO public.production_batch_colors (brand_id, model_id, batch_id, variant_id)
SELECT brand_id, model_id, id, variant_id
FROM public.production_batches
WHERE variant_id IS NOT NULL;

CREATE FUNCTION public.copy_primary_batch_color() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO public.production_batch_colors (brand_id, model_id, batch_id, variant_id)
    VALUES (NEW.brand_id, NEW.model_id, NEW.id, NEW.variant_id)
    ON CONFLICT DO NOTHING;
    RETURN NULL;
END;
$$;

CREATE TRIGGER production_batches_copy_primary_color
    AFTER INSERT ON public.production_batches
    FOR EACH ROW WHEN (NEW.variant_id IS NOT NULL)
    EXECUTE FUNCTION public.copy_primary_batch_color();
