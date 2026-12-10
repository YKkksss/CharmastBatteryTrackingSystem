ALTER TABLE public.revision_file_refs
    ALTER COLUMN file_version_id DROP NOT NULL,
    ALTER COLUMN grant_id DROP NOT NULL,
    ADD COLUMN external_url text,
    ADD CONSTRAINT revision_file_ref_source CHECK (
        (file_version_id IS NOT NULL AND grant_id IS NOT NULL AND external_url IS NULL)
        OR (file_version_id IS NULL AND grant_id IS NULL AND external_url IS NOT NULL
            AND role IN ('attachment', 'report', 'manual') AND external_url ~ '^https://'
            AND length(external_url) <= 2048)
    );
