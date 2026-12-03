ALTER TABLE public.emergency_publication_confirmations
    ADD UNIQUE (brand_id, batch_id, id),
    ADD COLUMN publication_job_id uuid UNIQUE REFERENCES public.background_jobs (id);

CREATE TABLE public.batch_publication_heads (
    brand_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    confirmation_id uuid NOT NULL,
    generation bigint NOT NULL CHECK (generation > 0),
    manifest_sha256 text COLLATE "C" NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    activated_at timestamptz NOT NULL,
    PRIMARY KEY (brand_id, batch_id),
    FOREIGN KEY (brand_id, batch_id, confirmation_id)
        REFERENCES public.emergency_publication_confirmations (brand_id, batch_id, id)
);
