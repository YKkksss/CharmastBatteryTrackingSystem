CREATE TABLE public.batch_publication_versions (
    brand_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    confirmation_id uuid NOT NULL,
    generation bigint NOT NULL CHECK (generation > 0),
    manifest_sha256 text COLLATE "C" NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    activated_at timestamptz NOT NULL,
    verified_at timestamptz NOT NULL,
    PRIMARY KEY (brand_id, batch_id, confirmation_id),
    UNIQUE (brand_id, batch_id, generation),
    FOREIGN KEY (brand_id, batch_id, confirmation_id)
        REFERENCES public.emergency_publication_confirmations (brand_id, batch_id, id)
);

INSERT INTO public.batch_publication_versions
    (brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at)
SELECT brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at
FROM public.batch_publication_heads
WHERE verified_at IS NOT NULL;

INSERT INTO public.batch_publication_versions
    (brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at)
SELECT c.brand_id, c.batch_id, c.id, (a.changes->>'generation')::bigint, a.changes->>'manifest_sha256',
    (a.changes->>'activated_at')::timestamptz, (j.result #>> '{verification,checked_at}')::timestamptz
FROM public.audit_events a
JOIN public.emergency_publication_confirmations c ON c.publication_job_id = a.correlation_id
JOIN public.background_jobs j ON j.id = c.publication_job_id
WHERE a.action = 'batch_publication_activate' AND a.outcome = 'success'
    AND j.state = 'succeeded' AND j.result->>'status' = 'verified'
    AND j.result->>'generation' = a.changes->>'generation'
    AND j.result #>> '{verification,checked_at}' IS NOT NULL
    AND a.changes->>'manifest_sha256' ~ '^[0-9a-f]{64}$'
    AND a.changes->>'activated_at' IS NOT NULL
ON CONFLICT DO NOTHING;

ALTER TABLE public.emergency_publication_confirmations
    ADD COLUMN rollback_source_id uuid,
    ADD COLUMN rollback_expected_generation bigint,
    ADD FOREIGN KEY (brand_id, batch_id, rollback_source_id)
        REFERENCES public.batch_publication_versions (brand_id, batch_id, confirmation_id),
    ADD CHECK (
        (rollback_source_id IS NULL AND rollback_expected_generation IS NULL)
        OR (rollback_source_id IS NOT NULL AND rollback_source_id <> id
            AND rollback_expected_generation IS NOT NULL AND rollback_expected_generation > 0)
    );
