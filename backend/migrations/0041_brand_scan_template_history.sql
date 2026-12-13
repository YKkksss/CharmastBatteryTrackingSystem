ALTER TABLE public.brand_scan_template_revisions
    ADD COLUMN revision_number bigint CHECK (revision_number > 0),
    ADD COLUMN restored_from_revision_id uuid,
    ADD COLUMN restored_by uuid REFERENCES public.app_users (id),
    ADD COLUMN restored_at timestamptz,
    ADD FOREIGN KEY (brand_id, restored_from_revision_id) REFERENCES public.brand_scan_template_revisions (brand_id, id),
    ADD CHECK (
        (restored_from_revision_id IS NULL) = (restored_by IS NULL)
        AND (restored_by IS NULL) = (restored_at IS NULL)
    );

WITH numbered AS (
    SELECT id, row_number() OVER (PARTITION BY brand_id ORDER BY submitted_at, id) AS revision_number
    FROM public.brand_scan_template_revisions
)
UPDATE public.brand_scan_template_revisions r
SET revision_number = numbered.revision_number
FROM numbered WHERE r.id = numbered.id;

ALTER TABLE public.brand_scan_template_revisions
    ALTER COLUMN revision_number SET NOT NULL,
    ADD UNIQUE (brand_id, revision_number);

ALTER TABLE public.brand_scan_templates
    ADD COLUMN draft_restored_from_revision_id uuid,
    ADD COLUMN draft_restored_by uuid REFERENCES public.app_users (id),
    ADD COLUMN draft_restored_at timestamptz,
    ADD FOREIGN KEY (brand_id, draft_restored_from_revision_id) REFERENCES public.brand_scan_template_revisions (brand_id, id),
    ADD CHECK (
        (draft_restored_from_revision_id IS NULL) = (draft_restored_by IS NULL)
        AND (draft_restored_by IS NULL) = (draft_restored_at IS NULL)
    );
