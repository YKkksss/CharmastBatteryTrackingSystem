CREATE TABLE public.library_file_models (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    file_id uuid NOT NULL REFERENCES public.library_files (id) ON DELETE CASCADE,
    model_id uuid NOT NULL REFERENCES public.product_models (id),
    UNIQUE (file_id, model_id)
);

CREATE INDEX library_file_models_model_idx ON public.library_file_models (model_id, file_id);

ALTER TABLE public.file_versions
    ALTER COLUMN blob_id DROP NOT NULL,
    ADD COLUMN purged_at timestamptz,
    ADD CONSTRAINT file_version_purge_state CHECK (
        (purged_at IS NULL AND blob_id IS NOT NULL)
        OR (purged_at IS NOT NULL AND blob_id IS NULL AND trashed_at IS NOT NULL)
    );

ALTER TABLE public.library_files
    ADD COLUMN purged_at timestamptz,
    ADD CONSTRAINT library_file_purge_state CHECK (purged_at IS NULL OR trashed_at IS NOT NULL);

CREATE INDEX file_refs_batch_publication_idx ON public.emergency_publication_confirmations
    USING gin ((review_data->'attachments') jsonb_path_ops);
CREATE INDEX file_refs_model_qr_draft_idx ON public.model_qr_pages
    USING gin ((source_data->'attachments') jsonb_path_ops);
CREATE INDEX file_refs_model_qr_pending_idx ON public.model_qr_reviews
    USING gin ((snapshot #> '{approved,attachments}') jsonb_path_ops) WHERE status = 'pending';
CREATE INDEX file_refs_model_qr_publish_idx ON public.background_jobs
    USING gin ((payload #> '{approved,attachments}') jsonb_path_ops) WHERE kind = 'model_qr.publish';

CREATE FUNCTION public.require_current_revision_file() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.file_version_id IS NULL THEN
        RETURN NEW;
    END IF;

    PERFORM f.id FROM public.file_versions v JOIN public.library_files f ON f.id = v.file_id
    WHERE v.id = NEW.file_version_id FOR SHARE OF f;

    IF EXISTS (
        SELECT 1 FROM public.file_versions v JOIN public.library_files f ON f.id = v.file_id
        JOIN public.file_brand_grants g ON g.file_version_id = v.id
        WHERE v.id = NEW.file_version_id AND g.brand_id = NEW.brand_id AND g.id = NEW.grant_id
            AND (f.trashed_at IS NOT NULL OR v.trashed_at IS NOT NULL OR g.revoked_at IS NOT NULL
                 OR g.revocation_requested_at IS NOT NULL)
    ) THEN
        RAISE EXCEPTION '文件版本或授权已不可用' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER revision_file_current_guard BEFORE INSERT OR UPDATE OF file_version_id, grant_id, brand_id
    ON public.revision_file_refs FOR EACH ROW EXECUTE FUNCTION public.require_current_revision_file();

UPDATE public.app_users SET
    operation_permissions = array_remove(COALESCE(operation_permissions, ARRAY[
        'brand.draft.edit', 'model.create', 'model.edit', 'model.copy', 'variant.create', 'variant.edit',
        'model.qr.create', 'model.qr.edit', 'model.qr.submit', 'model.content.edit', 'batch.create', 'batch.edit',
        'batch.content.edit', 'batch.attachments.edit', 'batch.review.submit', 'template.create', 'template.edit',
        'template.bind', 'model.import', 'batch.import', 'qr.export.single', 'qr.export.bulk'
    ]), 'file.upload'),
    permissions_version = permissions_version + 1,
    updated_at = CURRENT_TIMESTAMP
WHERE role = 'editor' AND NOT ('page.files' = ANY(page_permissions))
    AND (operation_permissions IS NULL OR 'file.upload' = ANY(operation_permissions));
