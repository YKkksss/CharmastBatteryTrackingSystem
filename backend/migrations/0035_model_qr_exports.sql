ALTER TABLE public.model_qr_codes
    ADD COLUMN export_job_id uuid REFERENCES public.background_jobs (id),
    ADD COLUMN last_verified_at timestamptz;
