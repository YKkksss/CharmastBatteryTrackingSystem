ALTER TABLE public.production_batches
    ALTER COLUMN batch_code DROP NOT NULL,
    ALTER COLUMN normalized_batch_code DROP NOT NULL,
    ALTER COLUMN manufacture_month DROP NOT NULL,
    ADD CONSTRAINT production_batches_code_null_pair CHECK ((batch_code IS NULL) = (normalized_batch_code IS NULL)),
    ADD UNIQUE (brand_id, model_id, id);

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
