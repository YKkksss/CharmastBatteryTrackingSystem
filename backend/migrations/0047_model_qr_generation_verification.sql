ALTER TABLE public.model_qr_codes
    ADD COLUMN generation_verification jsonb CHECK (jsonb_typeof(generation_verification) = 'object');
