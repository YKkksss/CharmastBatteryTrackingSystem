ALTER TABLE public.model_qr_codes ADD COLUMN first_downloaded_at timestamptz;

CREATE TABLE public.model_qr_withdrawal_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    qr_id uuid NOT NULL REFERENCES public.model_qr_codes (id),
    page_version bigint NOT NULL CHECK (page_version > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'returned')),
    snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    request_reason text NOT NULL CHECK (char_length(btrim(request_reason)) BETWEEN 1 AND 500),
    submitted_by uuid NOT NULL REFERENCES public.app_users (id),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_by uuid REFERENCES public.app_users (id),
    decided_at timestamptz,
    reason text,
    CHECK (decided_by IS DISTINCT FROM submitted_by),
    CHECK ((status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
        OR (status <> 'pending' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)),
    CHECK (status <> 'returned' OR COALESCE(char_length(btrim(reason)), 0) > 0)
);

CREATE UNIQUE INDEX model_qr_withdrawal_pending_idx
    ON public.model_qr_withdrawal_reviews (qr_id) WHERE status = 'pending';
CREATE INDEX model_qr_withdrawal_history_idx
    ON public.model_qr_withdrawal_reviews (qr_id, submitted_at DESC, id DESC);
