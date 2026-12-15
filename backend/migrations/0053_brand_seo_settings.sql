ALTER TABLE public.brand_domains ADD UNIQUE (brand_id, host);

CREATE TABLE public.brand_seo_settings (
    brand_id uuid PRIMARY KEY REFERENCES public.brand_workspaces (id),
    batch_policy text NOT NULL DEFAULT 'noindex' CHECK (batch_policy = 'noindex'),
    support_enabled boolean NOT NULL DEFAULT false,
    support_indexable boolean NOT NULL DEFAULT false CHECK (NOT support_indexable OR support_enabled),
    verification_status text NOT NULL DEFAULT 'not_started'
        CHECK (verification_status IN ('not_started', 'pending', 'verified')),
    verification_host text,
    verification_note text CHECK (char_length(verification_note) BETWEEN 1 AND 500),
    lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0),
    updated_by uuid NOT NULL REFERENCES public.app_users (id),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (brand_id, verification_host) REFERENCES public.brand_domains (brand_id, host),
    CHECK (verification_status <> 'verified' OR (verification_host IS NOT NULL AND verification_note IS NOT NULL))
);
