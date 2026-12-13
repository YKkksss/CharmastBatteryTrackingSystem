CREATE TABLE public.bulk_exchange_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id uuid NOT NULL REFERENCES public.app_users(id),
    operation text NOT NULL CHECK (operation IN ('import', 'export')),
    dataset text NOT NULL CHECK (dataset IN ('products', 'batches', 'full', 'links')),
    format text NOT NULL CHECK (format IN ('csv', 'xlsx')),
    mode text CHECK (mode IN ('create_drafts', 'update_drafts')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'invalid', 'executing', 'succeeded', 'failed')),
    version bigint NOT NULL DEFAULT 1,
    idempotency_key text NOT NULL,
    request_hash text NOT NULL,
    confirmation_key text,
    validation_digest text,
    selection jsonb NOT NULL DEFAULT '{}',
    summary jsonb NOT NULL DEFAULT '{"total":0,"valid":0,"duplicates":0,"invalid":0,"processed":0}',
    row_results jsonb NOT NULL DEFAULT '[]',
    phase text NOT NULL DEFAULT 'queued',
    error text,
    job_id uuid REFERENCES public.background_jobs(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    expires_at timestamptz NOT NULL DEFAULT clock_timestamp() + interval '7 days',
    UNIQUE(actor_id, idempotency_key),
    CHECK ((operation = 'import') = (mode IS NOT NULL))
);

CREATE INDEX bulk_exchange_actor_idx ON public.bulk_exchange_runs(actor_id, created_at DESC, id DESC);
CREATE INDEX bulk_exchange_expiry_idx ON public.bulk_exchange_runs(expires_at);

CREATE TABLE public.bulk_exchange_files (
    run_id uuid NOT NULL REFERENCES public.bulk_exchange_runs(id) ON DELETE CASCADE,
    id text NOT NULL CHECK (id IN ('source','data','errors')),
    filename text NOT NULL,
    media_type text NOT NULL,
    content bytea NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (run_id, id)
);

CREATE INDEX bulk_exchange_file_expiry_idx ON public.bulk_exchange_files(expires_at);
