ALTER TABLE public.background_jobs ADD COLUMN idempotency_key varchar(200) UNIQUE
    CHECK (idempotency_key IS NULL OR length(trim(idempotency_key)) > 0);
