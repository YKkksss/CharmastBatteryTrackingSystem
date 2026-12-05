ALTER TABLE public.batch_routes
    ADD COLUMN qr_verified_at timestamptz,
    ADD COLUMN qr_confirmation_id uuid,
    ADD CONSTRAINT batch_routes_qr_confirmation_fk
        FOREIGN KEY (brand_id, batch_id, qr_confirmation_id)
        REFERENCES public.emergency_publication_confirmations (brand_id, batch_id, id),
    ADD CONSTRAINT batch_routes_qr_verification_pair
        CHECK ((qr_verified_at IS NULL) = (qr_confirmation_id IS NULL));
