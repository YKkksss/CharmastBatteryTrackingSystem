ALTER TABLE public.brand_scan_template_reviews
    ADD COLUMN impact_snapshot jsonb CHECK (jsonb_typeof(impact_snapshot) = 'object');
