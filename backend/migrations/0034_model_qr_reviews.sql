CREATE TABLE public.model_qr_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    qr_id uuid NOT NULL REFERENCES public.model_qr_codes (id),
    page_version bigint NOT NULL CHECK (page_version > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'returned')),
    snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    participants uuid[] NOT NULL,
    submitted_by uuid NOT NULL REFERENCES public.app_users (id),
    submitted_at timestamptz NOT NULL DEFAULT now(),
    decided_by uuid REFERENCES public.app_users (id),
    decided_at timestamptz,
    reason text
);

CREATE UNIQUE INDEX model_qr_reviews_pending_idx ON public.model_qr_reviews (qr_id) WHERE status = 'pending';
CREATE INDEX model_qr_reviews_history_idx ON public.model_qr_reviews (qr_id, submitted_at DESC, id);
