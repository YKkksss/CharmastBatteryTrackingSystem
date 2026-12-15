ALTER TABLE public.scan_translation_units
    ADD COLUMN revision uuid NOT NULL DEFAULT gen_random_uuid();

ALTER TABLE public.scan_translation_sources
    ADD COLUMN revision uuid NOT NULL DEFAULT gen_random_uuid();
