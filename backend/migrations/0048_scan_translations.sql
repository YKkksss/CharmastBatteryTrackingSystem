CREATE TABLE public.scan_translation_sources (
    scope text NOT NULL CHECK (scope IN ('qr', 'template', 'public')),
    subject_id uuid NOT NULL,
    source_locale text NOT NULL,
    digest text NOT NULL,
    PRIMARY KEY (scope, subject_id)
);

CREATE TABLE public.scan_translation_units (
    scope text NOT NULL,
    subject_id uuid NOT NULL,
    locale text NOT NULL,
    field_key text NOT NULL,
    source_locale text NOT NULL,
    source_hash text NOT NULL,
    translated_text text NOT NULL,
    origin text NOT NULL CHECK (origin IN ('manual', 'automatic')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (scope, subject_id, locale, field_key, source_locale, source_hash),
    FOREIGN KEY (scope, subject_id) REFERENCES public.scan_translation_sources (scope, subject_id) ON DELETE CASCADE
);

CREATE TABLE public.scan_translation_jobs (
    scope text NOT NULL,
    subject_id uuid NOT NULL,
    locale text NOT NULL,
    digest text NOT NULL,
    job_id uuid NOT NULL UNIQUE REFERENCES public.background_jobs (id),
    PRIMARY KEY (scope, subject_id, locale),
    FOREIGN KEY (scope, subject_id) REFERENCES public.scan_translation_sources (scope, subject_id) ON DELETE CASCADE
);

ALTER TABLE public.named_brand_scan_templates
    ADD COLUMN translation_source_locale text NOT NULL DEFAULT 'en';

ALTER TABLE public.brand_scan_template_revisions
    ADD COLUMN translations jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(translations) = 'object');
