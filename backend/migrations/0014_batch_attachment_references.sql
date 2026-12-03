CREATE TABLE public.revision_file_refs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    revision_id uuid NOT NULL,
    slot_key text NOT NULL CHECK (length(btrim(slot_key)) BETWEEN 1 AND 180),
    role text NOT NULL CHECK (role IN ('attachment', 'report', 'declaration', 'manual', 'product_image', 'symbol', 'logo', 'favicon')),
    file_version_id uuid NOT NULL,
    grant_id uuid NOT NULL,
    category_id uuid REFERENCES public.file_categories (id),
    display_name text NOT NULL CHECK (length(btrim(display_name)) BETWEEN 1 AND 160),
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 500),
    version_label text CHECK (length(btrim(version_label)) BETWEEN 1 AND 80),
    visible boolean NOT NULL DEFAULT true,
    sort_order integer NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
    FOREIGN KEY (brand_id, revision_id) REFERENCES public.content_revisions (brand_id, id) ON DELETE RESTRICT,
    FOREIGN KEY (brand_id, file_version_id, grant_id)
        REFERENCES public.file_brand_grants (brand_id, file_version_id, id) ON DELETE RESTRICT,
    UNIQUE (brand_id, revision_id, id),
    UNIQUE (brand_id, revision_id, slot_key)
);

CREATE INDEX revision_file_refs_version_idx ON public.revision_file_refs (file_version_id, revision_id);
CREATE INDEX revision_file_refs_grant_idx ON public.revision_file_refs (grant_id);
