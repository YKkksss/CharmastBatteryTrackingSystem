CREATE INDEX model_qr_review_job_lookup_idx
    ON public.background_jobs ((payload->>'qr_id'), kind, created_at DESC, id DESC)
    WHERE kind IN ('model_qr.publish', 'model_qr.withdraw');
