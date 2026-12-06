ALTER TABLE public.product_models
    ADD COLUMN deleted_at timestamptz,
    ADD CONSTRAINT product_models_deleted_archived CHECK (deleted_at IS NULL OR status = 'archived'),
    DROP CONSTRAINT product_models_brand_id_model_key_key;

CREATE UNIQUE INDEX product_models_visible_key_idx
    ON public.product_models (brand_id, model_key) WHERE deleted_at IS NULL;
