ALTER TABLE public.brand_workspaces
    ADD COLUMN deleted_at timestamptz,
    ADD CONSTRAINT brand_workspaces_deleted_archived CHECK (deleted_at IS NULL OR status = 'archived');
