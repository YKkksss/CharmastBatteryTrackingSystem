CREATE TABLE public.emergency_publication_confirmations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    subject_id uuid NOT NULL,
    draft_revision_id uuid NOT NULL,
    brand_revision_id uuid NOT NULL,
    route_id uuid NOT NULL,
    draft_version bigint NOT NULL CHECK (draft_version > 0),
    preview_digest text COLLATE "C" NOT NULL CHECK (preview_digest ~ '^[0-9a-f]{64}$'),
    review_data jsonb NOT NULL CHECK (jsonb_typeof(review_data) = 'object'),
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
    confirmed_by uuid NOT NULL REFERENCES public.app_users (id),
    confirmed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    request_key text COLLATE "C" NOT NULL CHECK (request_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    FOREIGN KEY (brand_id, subject_id, batch_id) REFERENCES public.content_subjects (brand_id, id, batch_id),
    FOREIGN KEY (brand_id, subject_id, draft_revision_id) REFERENCES public.content_revisions (brand_id, subject_id, id),
    FOREIGN KEY (brand_id, brand_revision_id) REFERENCES public.content_revisions (brand_id, id),
    FOREIGN KEY (brand_id, batch_id, route_id) REFERENCES public.batch_routes (brand_id, batch_id, id),
    UNIQUE (brand_id, batch_id, confirmed_by, request_key),
    UNIQUE (brand_id, batch_id, preview_digest)
);

CREATE INDEX emergency_publication_confirmations_latest_idx
ON public.emergency_publication_confirmations (brand_id, batch_id, confirmed_at DESC, id DESC);
