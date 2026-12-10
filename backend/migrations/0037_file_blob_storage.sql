ALTER TABLE public.file_blobs
    ADD COLUMN storage_backend text NOT NULL DEFAULT 'local'
    CHECK (storage_backend IN ('local', 'cos'));

ALTER TABLE public.file_upload_sessions
    ADD COLUMN storage_backend text NOT NULL DEFAULT 'local'
    CHECK (storage_backend IN ('local', 'cos'));
