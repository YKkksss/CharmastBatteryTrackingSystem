ALTER TABLE public.brand_scan_template_reviews
    ADD COLUMN comparison_snapshot jsonb
        CHECK (comparison_snapshot IS NULL OR jsonb_typeof(comparison_snapshot) = 'object');
