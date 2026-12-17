ALTER TABLE public.visit_statistics_settings
    ADD COLUMN detail_started_at timestamptz,
    ALTER COLUMN retention_days SET DEFAULT 365;

UPDATE public.visit_statistics_settings
SET retention_days = 365
WHERE singleton AND retention_days = 90
  AND NOT EXISTS (SELECT 1 FROM public.audit_events WHERE action = 'update_visit_retention');

CREATE TABLE public.public_visit_details (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    visit_date date NOT NULL,
    visited_at timestamptz NOT NULL,
    ip inet NOT NULL,
    url text NOT NULL CHECK (url LIKE 'https://%'),
    brand_id uuid NOT NULL,
    model_id uuid NOT NULL,
    batch_id uuid,
    model_qr_id uuid,
    source text NOT NULL CHECK (source IN ('qr', 'direct')),
    region text NOT NULL,
    language text NOT NULL,
    browser text NOT NULL,
    device text NOT NULL,
    CHECK ((batch_id IS NULL) <> (model_qr_id IS NULL))
);

CREATE INDEX public_visit_details_date_idx ON public.public_visit_details (visit_date, id);
CREATE INDEX public_visit_details_time_idx ON public.public_visit_details (visited_at DESC, id DESC);
CREATE INDEX public_visit_details_brand_idx ON public.public_visit_details (brand_id, visit_date, model_id);
