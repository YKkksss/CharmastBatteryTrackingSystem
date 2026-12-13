ALTER TABLE public.library_files ALTER COLUMN owner_brand_id DROP NOT NULL;

ALTER TABLE public.file_brand_grants
    DROP CONSTRAINT file_brand_grants_basis_check,
    ADD CONSTRAINT file_brand_grants_basis_check CHECK (basis IN ('owner', 'admin_confirmed', 'library_shared'));

CREATE FUNCTION public.share_file_version_with_brands() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(708213003);
    INSERT INTO public.file_brand_grants (brand_id, file_version_id, basis, granted_by, reason)
    SELECT w.id, NEW.id, 'library_shared', NEW.uploaded_by, '文件库共享引用'
    FROM public.brand_workspaces w
    ON CONFLICT (file_version_id, brand_id) WHERE revoked_at IS NULL DO NOTHING;
    RETURN NEW;
END;
$$;

CREATE FUNCTION public.share_library_with_brand() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(708213003);
    INSERT INTO public.file_brand_grants (brand_id, file_version_id, basis, granted_by, reason)
    SELECT NEW.id, v.id, 'library_shared', v.uploaded_by, '文件库共享引用'
    FROM public.file_versions v
    WHERE v.purged_at IS NULL
    ON CONFLICT (file_version_id, brand_id) WHERE revoked_at IS NULL DO NOTHING;
    RETURN NEW;
END;
$$;

CREATE TRIGGER file_version_share_with_brands AFTER INSERT ON public.file_versions
    FOR EACH ROW EXECUTE FUNCTION public.share_file_version_with_brands();

CREATE TRIGGER brand_share_file_library AFTER INSERT ON public.brand_workspaces
    FOR EACH ROW EXECUTE FUNCTION public.share_library_with_brand();

INSERT INTO public.file_brand_grants (brand_id, file_version_id, basis, granted_by, reason)
SELECT w.id, v.id, 'library_shared', v.uploaded_by, '文件库共享引用'
FROM public.file_versions v CROSS JOIN public.brand_workspaces w
WHERE v.purged_at IS NULL AND NOT EXISTS (
    SELECT 1 FROM public.file_brand_grants g WHERE g.file_version_id = v.id AND g.brand_id = w.id
)
ON CONFLICT (file_version_id, brand_id) WHERE revoked_at IS NULL DO NOTHING;
