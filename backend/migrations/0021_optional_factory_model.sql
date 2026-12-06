ALTER TABLE public.product_models
    DROP CONSTRAINT product_models_factory_model_check,
    ALTER COLUMN factory_model SET DEFAULT '',
    ADD CONSTRAINT product_models_factory_model_check CHECK (length(factory_model) <= 120);
