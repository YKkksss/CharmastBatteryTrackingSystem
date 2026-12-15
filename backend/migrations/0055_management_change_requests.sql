CREATE TABLE public.management_change_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_type text NOT NULL CHECK (request_type IN (
        'brand_create', 'brand_update', 'brand_delete',
        'domain_change', 'security_change', 'member_change', 'formal_delete'
    )),
    applicant_id uuid NOT NULL REFERENCES public.app_users (id),
    applicant_name text NOT NULL,
    brand_id uuid REFERENCES public.brand_workspaces (id),
    target_label text NOT NULL CHECK (length(target_label) BETWEEN 1 AND 200),
    target_version bigint CHECK (target_version > 0),
    current_values jsonb NOT NULL CHECK (jsonb_typeof(current_values) = 'object'),
    proposed_values jsonb NOT NULL CHECK (jsonb_typeof(proposed_values) = 'object'),
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 2000),
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'approved', 'rejected', 'applied', 'conflict')),
    request_key text NOT NULL,
    request_digest text NOT NULL CHECK (request_digest ~ '^[a-f0-9]{64}$'),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reviewer_id uuid REFERENCES public.app_users (id),
    reviewer_name text,
    reviewed_at timestamptz,
    decision_note text,
    implementer_id uuid REFERENCES public.app_users (id),
    implementer_name text,
    implemented_at timestamptz,
    implementation_note text,
    result_brand_id uuid REFERENCES public.brand_workspaces (id),
    UNIQUE (applicant_id, request_key),
    CHECK (applicant_id IS DISTINCT FROM reviewer_id),
    CHECK (applicant_id IS DISTINCT FROM implementer_id),
    CHECK ((state = 'pending') = (reviewer_id IS NULL)),
    CHECK ((reviewer_id IS NULL) = (reviewed_at IS NULL)),
    CHECK ((state = 'applied') = (implementer_id IS NOT NULL)),
    CHECK ((implementer_id IS NULL) = (implemented_at IS NULL))
);

CREATE INDEX management_change_requests_order_idx
    ON public.management_change_requests (submitted_at DESC, id);

CREATE INDEX management_change_requests_applicant_idx
    ON public.management_change_requests (applicant_id, submitted_at DESC, id);
