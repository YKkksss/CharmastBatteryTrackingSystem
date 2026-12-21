ALTER TABLE public.model_qr_reviews
    DROP CONSTRAINT model_qr_reviews_status_check,
    ADD CONSTRAINT model_qr_reviews_status_check
        CHECK (status IN ('pending', 'approved', 'returned', 'cancelled'));
