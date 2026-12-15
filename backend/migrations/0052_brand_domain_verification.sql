ALTER TABLE public.brand_domains
    ADD COLUMN lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0);

CREATE TABLE public.brand_domain_create_requests (
    actor_id uuid NOT NULL REFERENCES public.app_users (id),
    request_key text NOT NULL,
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    domain_id uuid NOT NULL REFERENCES public.brand_domains (id),
    PRIMARY KEY (actor_id, request_key)
);

CREATE INDEX background_jobs_brand_domain_verification_idx
    ON public.background_jobs ((payload->>'domain_id'), created_at DESC, id DESC)
    WHERE kind = 'brand.domain.verify';
