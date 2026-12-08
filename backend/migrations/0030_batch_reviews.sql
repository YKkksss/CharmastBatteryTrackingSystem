CREATE TABLE public.batch_reviews (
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
    source_data jsonb NOT NULL CHECK (jsonb_typeof(source_data) = 'object'),
    participants jsonb NOT NULL CHECK (jsonb_typeof(participants) = 'array'),
    submitted_by uuid NOT NULL REFERENCES public.app_users (id),
    submitted_name text NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    request_key text COLLATE "C" NOT NULL CHECK (request_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'returned')),
    decided_by uuid REFERENCES public.app_users (id),
    decided_name text,
    decided_at timestamptz,
    decision_reason text CHECK (length(btrim(decision_reason)) BETWEEN 1 AND 500),
    confirmation_id uuid UNIQUE,
    FOREIGN KEY (brand_id, subject_id, batch_id) REFERENCES public.content_subjects (brand_id, id, batch_id),
    FOREIGN KEY (brand_id, subject_id, draft_revision_id) REFERENCES public.content_revisions (brand_id, subject_id, id),
    FOREIGN KEY (brand_id, brand_revision_id) REFERENCES public.content_revisions (brand_id, id),
    FOREIGN KEY (brand_id, batch_id, route_id) REFERENCES public.batch_routes (brand_id, batch_id, id),
    FOREIGN KEY (brand_id, batch_id, confirmation_id) REFERENCES public.emergency_publication_confirmations (brand_id, batch_id, id),
    UNIQUE (brand_id, batch_id, submitted_by, request_key),
    CHECK (participants @> jsonb_build_array(jsonb_build_object('id', submitted_by))),
    CHECK (decided_by IS NULL OR NOT participants @> jsonb_build_array(jsonb_build_object('id', decided_by))),
    CHECK (
        (status = 'pending' AND decided_by IS NULL AND decided_name IS NULL AND decided_at IS NULL
            AND decision_reason IS NULL AND confirmation_id IS NULL)
        OR (status = 'returned' AND decided_by IS NOT NULL AND decided_name IS NOT NULL AND decided_at IS NOT NULL
            AND decision_reason IS NOT NULL AND confirmation_id IS NULL)
        OR (status = 'approved' AND decided_by IS NOT NULL AND decided_name IS NOT NULL AND decided_at IS NOT NULL
            AND confirmation_id IS NOT NULL)
    )
);

CREATE UNIQUE INDEX batch_reviews_pending_idx ON public.batch_reviews (brand_id, batch_id) WHERE status = 'pending';
CREATE INDEX batch_reviews_history_idx ON public.batch_reviews (brand_id, batch_id, submitted_at DESC, id DESC);
CREATE INDEX batch_reviews_queue_idx ON public.batch_reviews (status, submitted_at DESC, id DESC);
