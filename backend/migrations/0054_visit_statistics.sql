CREATE TABLE public.visit_statistics_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    enabled_at timestamptz,
    coverage_start date,
    processed_through_at timestamptz,
    retention_days integer NOT NULL DEFAULT 90 CHECK (retention_days BETWEEN 1 AND 365)
);

INSERT INTO public.visit_statistics_settings DEFAULT VALUES;

CREATE TABLE public.public_visit_daily (
    visit_date date NOT NULL,
    brand_id uuid NOT NULL,
    model_id uuid NOT NULL,
    batch_id uuid,
    model_qr_id uuid,
    source text NOT NULL CHECK (source IN ('qr', 'direct')),
    region text NOT NULL CHECK (region ~ '^([A-Z]{2}|unknown)$'),
    language text NOT NULL,
    browser text NOT NULL,
    device text NOT NULL,
    pv bigint NOT NULL CHECK (pv > 0),
    visitor_bitmap bit(16384) NOT NULL,
    UNIQUE NULLS NOT DISTINCT
        (visit_date, brand_id, model_id, batch_id, model_qr_id, source, region, language, browser, device),
    CHECK ((batch_id IS NULL) <> (model_qr_id IS NULL)),
    CHECK (model_qr_id IS NULL OR source = 'qr')
);

CREATE INDEX public_visit_daily_brand_date_idx ON public.public_visit_daily (brand_id, visit_date);

CREATE TABLE public.visit_statistics_partial_days (
    visit_date date PRIMARY KEY
);

CREATE TABLE public.visit_statistics_spool_offsets (
    minute timestamptz PRIMARY KEY,
    byte_offset bigint NOT NULL CHECK (byte_offset >= 0)
);
